"""Rank today's candidates with a small, account-scoped nudge from recent production picks.

Only the selected ('제작') candidate of earlier days counts. '수정' and '보류' leave no trace, and
picks from another Clef account or without an account are ignored. The audience-fit group is
always the primary key, so the nudge only reorders candidates inside the same group.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
from collections import Counter
from datetime import date, timedelta

HISTORY_PICKS = 10      # most recent production picks considered
HISTORY_DAYS = 60       # calendar days before the board day
SIMILAR_FROM = 0.2      # below this similarity there is no bonus
SIMILAR_FULL = 0.6      # at or above this similarity the bonus is capped
MAX_BONUS = 0.5         # in log10(views) units: at most about 3x views inside the same fit group
FIT_ORDER = {'high': 0, 'medium': 1, 'low': 2}
DAY_NAME = re.compile(r'\d{4}-\d{2}-\d{2}')
_cache: dict = {}
_cache_lock = threading.Lock()


def account_key(request):
    """Return a one-way key for the Clef account behind this request, or '' when unknown.

    Like Clef calls, the tab's account header wins and the server's account is the fallback.
    """
    account = request.headers.get('X-Clef-Account') or os.getenv('CLOUDFLARE_ACCOUNT_ID', '')
    if not re.fullmatch('[a-fA-F0-9]{32}', account):
        return ''
    return hashlib.sha256(('reel-room/clef/' + account.lower()).encode()).hexdigest()[:24]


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
    """Production picks made by the same account in the HISTORY_DAYS before `day`, newest first."""
    if not key:
        return []
    since = (date.fromisoformat(day) - timedelta(days=HISTORY_DAYS)).isoformat()
    paths = sorted((p for p in (root/'daily-picks').glob('*.json')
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
            board = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        row = next((r for r in board.get('items', []) if r.get('id') == board.get('selected')), None)
        if row and row.get('decision') == 'pick' and row.get('picked_by') == key:
            picks.append(row)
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


def present(root, board, request):
    """Attach the account-scoped order used by the screen to a board response (not persisted)."""
    history = recent_picks(root, board['day'], account_key(request))
    items, audience = board.get('items', []), board.get('audience', '')
    order, bonuses = ranking(items, audience, history)
    base = {cid: i for i, cid in enumerate(ranking(items, audience, [])[0])} if bonuses else {}
    lifted = [cid for i, cid in enumerate(order) if cid in bonuses and i < base[cid]]
    return {**board, 'rank': order, 'affinity': bonuses, 'lifted': lifted, 'feedback_picks': len(history)}
