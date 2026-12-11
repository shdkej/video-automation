"""Rank today's candidates with a small, account-scoped nudge from recent production picks.

Feedback history is kept apart from the shared daily board: one file per Clef account and day
under ``feedback-picks/<key>/YYYY-MM-DD.json``. The shared board, its ``selected`` candidate and
the Clef calls are unchanged.

An account is trusted only when the tab itself sent both the Clef account ID and token, and that
exact pair has completed a Clef call before (recorded as ``verified.json``). The server's fallback
account is shared by everyone who leaves the Clef connection empty, so it never reads or writes
feedback. The key hashes the account with its token, so knowing an account ID alone does not
reach its history. Without a trusted key the order is the plain fit-then-views order.

Only '제작' leaves a pick; '수정'/'보류' clear that account's own pick for the day and add no
penalty. The audience-fit group is always the primary key, so the nudge only reorders inside it.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import threading
from collections import Counter
from datetime import date, datetime, timedelta, timezone

HISTORY_PICKS = 10      # most recent production picks considered
HISTORY_DAYS = 60       # calendar days before the board day
SIMILAR_FROM = 0.2      # below this similarity there is no bonus
SIMILAR_FULL = 0.6      # at or above this similarity the bonus is capped
MAX_BONUS = 0.5         # in log10(views) units: at most about 3x views inside the same fit group
FIT_ORDER = {'high': 0, 'medium': 1, 'low': 2}
DAY_NAME = re.compile(r'\d{4}-\d{2}-\d{2}')
FOLDER = 'feedback-picks'
log = logging.getLogger(__name__)
_cache: dict = {}
_cache_lock = threading.Lock()


def tab_key(request):
    """Key for the Clef account+token sent by this tab, or '' (the server fallback never counts)."""
    account = request.headers.get('X-Clef-Account', '')
    token = request.headers.get('X-Clef-Token', '')
    if not re.fullmatch('[a-fA-F0-9]{32}', account) or not re.fullmatch('[!-~]{1,512}', token):
        return ''
    return hashlib.sha256(('reel-room/clef/' + account.lower() + '\n' + token).encode()).hexdigest()


def mark_verified(store, key):
    """Call only after a Clef call that used exactly this tab's account and token succeeded.

    Best effort: a feedback write failure must never cost the Clef result it follows.
    """
    path = store.root/FOLDER/key/'verified.json' if key else None
    try:
        if path and not path.exists():
            store.write_json(path, {'verified_at': datetime.now(timezone.utc).isoformat(timespec='seconds')})
    except Exception:   # noqa: BLE001 - feedback is optional; the board and Clef call stay intact
        log.warning('Could not record Clef feedback verification', exc_info=True)


def trusted_key(store, request):
    key = tab_key(request)
    return key if key and (store.root/FOLDER/key/'verified.json').is_file() else ''


def snapshot(row):
    source = row.get('source') or {}
    return {'id': row['id'], 'title': row['title'],
            'source': {'description': (source.get('description') or '')[:200], 'credit': source.get('credit', '')}}


def record(store, key, day, cid, decision, row):
    """Store this account's own decision for the day; other accounts and the board are untouched."""
    if not key:
        return
    try:
        _record(store, key, day, cid, decision, row)
    except Exception:   # noqa: BLE001 - never block the shared decision on optional feedback
        log.warning('Could not record Clef feedback decision', exc_info=True)


def _record(store, key, day, cid, decision, row):
    path = store.root/FOLDER/key/(day + '.json')
    with store.lock:
        try:
            current = json.loads(path.read_text())
        except (OSError, ValueError):
            current = {'day': day, 'pick': None}
        if decision == 'pick':
            current['pick'] = snapshot(row)
        elif (current.get('pick') or {}).get('id') == cid:
            current['pick'] = None
        else:
            return
        store.write_json(path, current)


def fit(row, audience):
    """Mirror the screen: a triage counts only for the current audience, title and description."""
    t = row.get('triage') or {}
    description = (row.get('source') or {}).get('description', '')
    if t.get('audience') == audience and t.get('title') == row['title'] and t.get('description') == description:
        return t.get('fit', '')
    return ''


def features(row):
    source = row.get('source') or {}
    text = re.sub(r'[^\w]+', ' ', (row['title'] + ' ' + (source.get('description') or '')[:200]).lower())
    grams = Counter()
    for word in text.split():
        if len(word) == 1:
            grams[word] += 1
        grams.update(word[i:i+2] for i in range(len(word) - 1))
    if source.get('credit'):
        grams['@channel:' + source['credit']] += 2
    return grams


def similarity(a, b):
    dot = sum(v * b[k] for k, v in a.items() if k in b)
    norm = math.sqrt(sum(v*v for v in a.values()) * sum(v*v for v in b.values()))
    return dot / norm if norm else 0.0


def recent_picks(root, day, key):
    """This account's production picks in the HISTORY_DAYS before `day`, newest first."""
    if not key:
        return []
    since = (date.fromisoformat(day) - timedelta(days=HISTORY_DAYS)).isoformat()
    paths = sorted((p for p in (root/FOLDER/key).glob('*.json')
                    if DAY_NAME.fullmatch(p.stem) and since <= p.stem < day), reverse=True)
    try:
        signature = tuple((p.stem, s.st_mtime_ns, s.st_size, s.st_ino) for p in paths for s in [p.stat()])
    except OSError:
        signature = None
    cache_key = (str(root), day, key)
    with _cache_lock:
        hit = _cache.get(cache_key)
        if signature is not None and hit and hit[0] == signature:
            return hit[1]
    picks = []
    for path in paths:
        try:
            pick = json.loads(path.read_text()).get('pick')
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(pick, dict) and pick.get('id') and isinstance(pick.get('title'), str):
            picks.append(pick)
            if len(picks) >= HISTORY_PICKS:
                break
    if signature is not None:
        with _cache_lock:
            if len(_cache) > 64:
                _cache.clear()
            _cache[cache_key] = (signature, picks)
    return picks


def bonus(row, history):
    others = [pick for pick in history if pick['id'] != row['id']]   # an already-made video gets no nudge
    if not others:
        return 0.0
    mine = features(row)
    best = max(similarity(mine, features(pick)) for pick in others)
    scale = min(1.0, max(0.0, (best - SIMILAR_FROM) / (SIMILAR_FULL - SIMILAR_FROM)))
    return round(MAX_BONUS * scale, 4)


def ranking(items, audience, history):
    """Return (ordered ids, bonus by id). With no history this equals fit group, then views."""
    bonuses = {row['id']: bonus(row, history) for row in items}

    def order(row):
        views = (row.get('source') or {}).get('views') or 0
        return (FIT_ORDER.get(fit(row, audience), 3), -(math.log10(views + 1) + bonuses[row['id']]), -views)
    return [row['id'] for row in sorted(items, key=order)], {k: v for k, v in bonuses.items() if v}


def present(store, board, request):
    """Attach the account-scoped order used by the screen to a board response (not persisted)."""
    history = recent_picks(store.root, board['day'], trusted_key(store, request))
    items, audience = board.get('items', []), board.get('audience', '')
    order, bonuses = ranking(items, audience, history)
    base = {cid: i for i, cid in enumerate(ranking(items, audience, [])[0])} if bonuses else {}
    lifted = [cid for i, cid in enumerate(order) if cid in bonuses and i < base[cid]]
    return {**board, 'rank': order, 'affinity': bonuses, 'lifted': lifted, 'feedback_picks': len(history)}
