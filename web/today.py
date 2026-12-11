"""Daily video shortlist, stored on the studio's persistent volume."""
from __future__ import annotations

import os
import re
import threading
import uuid
from datetime import date, timedelta

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, StringConstraints
from typing import Annotated
from requests import Session
from youtube_transcript_api import YouTubeTranscriptApi, NoTranscriptFound, TranscriptsDisabled, RequestBlocked
from youtube_transcript_api._errors import YouTubeTranscriptApiException

from web import studio_ai, today_feedback

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
CANDIDATE = Annotated[str, StringConstraints(pattern=r'^[A-Za-z0-9_-]{1,40}$')]
CLOUD_MODEL = '@cf/cloudflare/clef'


class Search(BaseModel):
    query: Text


class Draft(BaseModel):
    title: Text
    script: str = Field(default='', max_length=12000)


class Audience(BaseModel):
    audience: Text


def search_since():
    return (date.today() - timedelta(days=90)).isoformat() + 'T00:00:00Z'


def video_page(query, token, seen_ids, since):
    """Fetch one page with its metadata, excluding previously committed videos."""
    key = os.getenv('YOUTUBE_API_KEY') or os.getenv('GOG_YOUTUBE_API_KEY')
    if not key:
        raise HTTPException(503, 'YouTube 검색 키가 필요합니다. 직접 후보를 추가할 수 있어요.')
    params = {'part': 'snippet', 'type': 'video', 'q': query, 'maxResults': 50,
              'publishedAfter': since, 'order': 'viewCount', 'key': key}
    if token:
        params['pageToken'] = token
    try:
        with studio_ai._http_client() as client:
            page = studio_ai._json_get(client, studio_ai.YOUTUBE_API, params)
            unique = {}
            for ref in studio_ai._youtube_items(page, query, limit=50):
                vid = ref['id'][8:]
                if vid not in seen_ids:
                    unique.setdefault(vid, ref)
                if len(seen_ids) + len(unique) >= 100:
                    break
            if unique:
                stats = studio_ai._json_get(client, 'https://www.googleapis.com/youtube/v3/videos', {
                    'part': 'statistics,snippet', 'id': ','.join(unique), 'key': key})
                details = {r['id']: r for r in stats.get('items', [])}
                for vid, ref in unique.items():
                    detail = details.get(vid, {})
                    snippet = detail.get('snippet', {})
                    count = detail.get('statistics', {}).get('viewCount')
                    ref.update(video_id=vid, views=int(count) if str(count).isdigit() else None,
                               published=snippet.get('publishedAt', ''),
                               description=(snippet.get('description') or '')[:500])
            next_token = page.get('nextPageToken') if len(seen_ids) + len(unique) < 100 else None
            return list(unique.values()), next_token
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise HTTPException(502, 'YouTube 검색에 실패했습니다. 검색 키와 할당량을 확인한 뒤 다시 시도해 주세요.') from None


def search_videos(query):
    refs = []
    tokens = set()
    token = None
    since = search_since()
    while True:
        page, token = video_page(query, token, {r['video_id'] for r in refs}, since)
        refs.extend(page)
        if not token or token in tokens:
            return refs
        tokens.add(token)


class TimedSession(Session):
    def request(self, *args, **kwargs):
        kwargs.setdefault('timeout', (3, 6))
        return super().request(*args, **kwargs)


def fetch_captions(video_id):
    try:
        with TimedSession() as session:
            tracks = YouTubeTranscriptApi(http_client=session).list(video_id)
            try:
                track = tracks.find_transcript(['ko', 'en'])
            except NoTranscriptFound:
                track = next(iter(tracks), None)
            if track is None:
                return 'absent', ''
            lines = [s.text.strip() for s in track.fetch() if s.start < 30 and s.text.strip()]
            return ('ready', '\n'.join(lines)[:3000]) if lines else ('empty', '')
    except (NoTranscriptFound, TranscriptsDisabled):
        return 'absent', ''
    except RequestBlocked:
        return 'blocked', ''
    except (YouTubeTranscriptApiException, OSError, ValueError):
        return 'failed', ''


def credentials(request):
    account = request.headers.get('X-Clef-Account') or os.getenv('CLOUDFLARE_ACCOUNT_ID', '')
    token = request.headers.get('X-Clef-Token') or os.getenv('CLOUDFLARE_API_TOKEN', '')
    if not re.fullmatch('[a-fA-F0-9]{32}', account) or not re.fullmatch('[!-~]{1,512}', token):
        raise HTTPException(503, 'Clef 연결에서 Cloudflare 계정 ID와 Workers AI 토큰을 입력해 주세요.')
    return account, token


def choice(instructions, criteria):
    return {'type': 'choice', 'instructions': instructions, 'criteria': criteria}


def evaluate(audience, item, account, token):
    draft = item['script'].strip()
    excerpt = draft or item['captions']
    scope = '내 대본 도입부' if draft else '참고 영상 첫 30초' if excerpt else '제목'
    lines = [line.strip()[:300] for line in re.split(r'[\n]+|(?<=[.!?。])\s+', excerpt) if line.strip()][:10]
    evidence = {f'line_{i}': s for i, s in enumerate(lines)}
    questions = {
        'fit': choice('대상 시청자에게 이 제목을 오늘 영상으로 제안할 적합도를 판단하세요.', {
            'high': '대상과 볼 이유가 분명함', 'medium': '관심은 맞지만 제목을 구체화해야 함', 'low': '대상과의 연결이 약함'}),
        'click': choice('대상 시청자가 제목을 누를 가장 강한 이유는?', {
            'problem': '겪고 있는 문제의 답을 기대해요.', 'outcome': '어떤 결과가 나올지 궁금해요.',
            'example': '구체적인 사례를 보고 싶어요.', 'unclear': '누를 이유가 아직 뚜렷하지 않아요.'})}
    if lines:
        questions['risk'] = choice('제공된 도입부에서 가장 큰 이탈 요인은?', {
            'delay': '본론이 늦게 시작돼요.', 'mismatch': '제목에서 기대한 내용과 거리가 있어요.',
            'context': '맥락을 이해하기 어려워요.', 'none': '뚜렷한 이탈 요인이 보이지 않아요.'})
        questions['evidence'] = choice('도입부 판단의 근거가 되는 원문 한 줄을 고르세요.',
                                        {**evidence, 'unknown': '해당 문장 없음'})
    try:
        response = httpx.post(f'https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{CLOUD_MODEL}',
                              headers={'Authorization': 'Bearer ' + token}, timeout=25,
                              json={'model': 'clef', 'state': {'audience': audience, 'title': item['title'],
                                    'evidence_source': scope, 'lines': evidence}, 'questions': questions})
        response.raise_for_status()
        answers = response.json()['result']['answers']
        codes = {k: answers[k]['choice'] for k in questions}
        labels = {k: q['criteria'][codes[k]] for k, q in questions.items()}
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise HTTPException(502, 'Clef 판정을 받지 못했어요. 연결 권한·사용 한도를 확인하고 다시 시도해 주세요.') from None
    return {'fit': codes['fit'], 'click': labels['click'], 'risk': labels.get('risk', ''),
            'quote': evidence.get(codes.get('evidence'), ''), 'scope': scope,
            'title': item['title'], 'audience': audience}


def create_router(store, project_defaults, now):
    router = APIRouter(prefix='/today')
    captions_limit = threading.BoundedSemaphore(4)
    clef_limit = threading.BoundedSemaphore(4)

    def path(day):
        return store.root/'daily-picks'/(day.isoformat()+'.json')

    def load(day):
        import json
        try:
            return json.loads(path(day).read_text())
        except FileNotFoundError:
            return {'day': day.isoformat(), 'audience': '', 'items': [], 'selected': None}

    def change(day, fn):
        with store.lock:
            board = load(day)
            result = fn(board)
            store.write_json(path(day), board)
            return result

    def item(board, cid):
        for i in board['items']:
            if i['id'] == cid:
                return i
        raise HTTPException(404, '후보를 찾을 수 없습니다.')

    def add(board, cid, title, source=None):
        existing = next((i for i in board['items'] if i['id'] == cid), None)
        if existing:
            return existing
        row = dict(id=cid, title=title, script='', source=source, captions='', status='pending' if source else 'manual',
                   review=None, previous=None, decision='', imported_at=now())
        board['items'].append(row)
        return row

    def invalidate(row):
        if row['review']:
            row['previous'] = row['review']
            row['review'] = None

    def present(board, request):
        return today_feedback.present(store, board, request)

    @router.get('/{day}')
    def get(day: date, request: Request):
        return present(load(day), request)

    @router.put('/{day}/audience')
    def audience(day: date, body: Audience, request: Request):
        def update(board):
            if board['audience'] != body.audience:
                board['audience'] = body.audience
                for row in board['items']:
                    invalidate(row)
            return board
        return present(change(day, update), request)

    @router.post('/{day}/search')
    def search(day: date, body: Search):
        refs = search_videos(body.query)
        return change(day, lambda b: [add(b, r['video_id'], r['title'], r) for r in refs])

    @router.put('/{day}/draft/{cid}')
    def save(day: date, cid: CANDIDATE, body: Draft):
        def update(board):
            row = (add(board, cid, body.title) if re.fullmatch('own-[a-f0-9]{32}', cid) else item(board, cid))
            if (row['title'], row['script']) != (body.title, body.script):
                invalidate(row)
            row.update(title=body.title, script=body.script)
            return row
        return change(day, update)

    @router.post('/{day}/captions/{cid}')
    def captions(day: date, cid: CANDIDATE):
        row = item(load(day), cid)
        if not row['source'] or row['status'] == 'ready':
            return row
        if not captions_limit.acquire(blocking=False):
            raise HTTPException(429, '자막을 가져오는 중입니다. 잠시 후 다시 시도해 주세요.')
        try:
            status, content = fetch_captions(row['source']['video_id'])
        finally:
            captions_limit.release()
        def update(board):
            row = item(board, cid)
            if row['status'] != 'ready':
                if content and not row['script']:
                    invalidate(row)
                row.update(status=status, captions=content)
            return row
        return change(day, update)

    @router.post('/{day}/review/{cid}')
    def review(day: date, cid: CANDIDATE, request: Request):
        board = load(day)
        row = item(board, cid)
        if not board['audience']:
            raise HTTPException(422, '먼저 대상 시청자를 입력해 주세요.')
        if row['review']:
            return row
        account, token = credentials(request)
        if not clef_limit.acquire(blocking=False):
            raise HTTPException(429, '판정 중인 후보가 있어요. 잠시 후 다시 시도해 주세요.')
        try:
            result = evaluate(board['audience'], row, account, token)
        finally:
            clef_limit.release()
        def update(current):
            latest = item(current, cid)
            if current['audience'] != board['audience'] or any(latest[k] != row[k] for k in ('title','script','captions')):
                raise HTTPException(409, '후보 내용이 바뀌었어요. 새 내용으로 다시 검토해 주세요.')
            latest['review'] = result
            return latest
        saved = change(day, update)
        today_feedback.mark_verified(store, today_feedback.tab_key(request))   # this tab's own pair worked
        return saved

    @router.put('/{day}/decision/{cid}/{decision}')
    def decide(day: date, cid: CANDIDATE, decision: str, request: Request):
        if decision not in ('pick', 'revise', 'hold'):
            raise HTTPException(422, '제작·수정·보류 중 하나를 선택해 주세요.')
        key = today_feedback.trusted_key(store, request)   # '' when no verified tab account: no feedback
        def update(board):
            row = item(board, cid)
            if decision == 'pick':
                if board['selected'] and board['selected'] != cid:
                    item(board, board['selected'])['decision'] = ''
                board['selected'] = cid
                pid = uuid.uuid5(uuid.NAMESPACE_URL, 'reel-room/today/'+day.isoformat()+'/'+cid).hex
                if not (store.directory(pid)/'project.json').exists():
                    data = project_defaults(title=row['title'][:120], script=row['script'], audience=board['audience'],
                                            references=[row['source']] if row['source'] else []).model_dump()
                    store.save(dict(**data, id=pid, assets=[], created_at=now()))
                row['project'] = pid
            elif board['selected'] == cid:
                board['selected'] = None
            row['decision'] = decision
            return board
        board = change(day, update)
        # Only after the shared board is saved: this account's own copy, never another account's.
        today_feedback.record(store, key, day.isoformat(), cid, decision, item(board, cid))
        return present(board, request)
    from web.today_batch import attach_batch
    attach_batch(router, store, load, change, add, invalidate, now, present)
    return router
