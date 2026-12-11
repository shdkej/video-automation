"""Production picks nudge similar candidates only for the verified Clef account that made them."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from web import today, today_feedback, today_batch
from web.studio import ProjectPatch, StudioStore, now

AUDIENCE = '1인 가구 직장인'
A, B = 'a'*32, 'b'*32
PREVIOUS, DAY, NEXT = '/today/2026-12-10', '/today/2026-12-11', '/today/2026-12-12'
# Fixed pool: (id, fit, views, title, channel)
POOL = [
    ('morningrout', 'high', 9000, '출근 전 아침 루틴 만들기', '루틴채널'),
    ('deskorganiz', 'high', 5000, '작은 방 책상 정리 노하우', '정리채널'),
    ('hikingtrail', 'high', 4000, '주말 등산 코스 모음', '산채널'),
    ('desklowview', 'high', 100, '책상 정리 전후 비교', '새채널'),
    ('deskvlogmed', 'medium', 100000, '책상 정리 브이로그', '브이채널'),
    ('cookinglow0', 'low', 50000, '캠핑 요리 모음', '캠핑채널'),
]
BASELINE = [p[0] for p in POOL]
A_AFTER = ['deskorganiz', 'morningrout', 'hikingtrail', 'desklowview', 'deskvlogmed', 'cookinglow0']
B_AFTER = ['hikingtrail', 'morningrout', 'deskorganiz', 'desklowview', 'deskvlogmed', 'cookinglow0']


def H(account=None, token=None):
    headers = {}
    if account:
        headers['X-Clef-Account'] = account
    if token or account:
        headers['X-Clef-Token'] = token or 'token-' + (account or 'x')[0]
    return headers


def row(cid, fit, views, title, channel):
    source = {'video_id': cid, 'title': title, 'views': views, 'description': '', 'credit': channel}
    return {'id': cid, 'title': title, 'script': '', 'source': source, 'captions': '', 'status': 'pending',
            'review': None, 'previous': None, 'decision': '', 'imported_at': now(),
            'triage': {'fit': fit, 'reason': 'test', 'title': title, 'description': '', 'audience': AUDIENCE}}


def board(day, rows):
    return {'day': day, 'audience': AUDIENCE, 'items': rows, 'selected': None}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv('CLOUDFLARE_ACCOUNT_ID', raising=False)
    monkeypatch.delenv('CLOUDFLARE_API_TOKEN', raising=False)
    monkeypatch.setattr(today, 'evaluate', lambda aud, r, account, token: {'title': r['title'], 'audience': aud})
    store = StudioStore(tmp_path)
    past = [row('pastdesk000', 'high', 7000, '작은 방 책상 정리 방법', '정리채널'),
            row('pastother00', 'high', 7000, '주말 등산 코스 추천', '산채널'),
            row('verifyrow00', 'low', 1, '검증용', '검증채널')]
    for day, rows in (('2026-12-10', past), ('2026-12-11', [row(*p) for p in POOL]),
                      ('2026-12-12', [row(*p) for p in POOL])):
        store.write_json(tmp_path/'daily-picks'/(day+'.json'), board(day, rows))
    app = FastAPI()
    app.include_router(today.create_router(store, ProjectPatch, now))
    return TestClient(app), store


def verify(client, account, token=None):
    """A successful (fake, free) Clef review with the tab's own pair is what makes it trusted."""
    for day in (PREVIOUS, DAY, NEXT):
        client.put(day+'/draft/own-'+account[0]*32, json={'title': '검증 '+day[-2:]}).raise_for_status()
    assert client.post(PREVIOUS+'/review/own-'+account[0]*32, headers=H(account, token)).is_success


def rank(client, day=DAY, headers=None):
    return client.get(day+'/board', headers=headers or {}).json()['rank']


def pool_order(order):
    return [cid for cid in order if not cid.startswith('own-')]


def feedback_files(store):
    return sorted(p.relative_to(store.root/'feedback-picks').as_posix()
                  for p in (store.root/'feedback-picks').glob('*/*.json')) if (store.root/'feedback-picks').exists() else []


def test_no_history_keeps_existing_order(env):
    client, _ = env
    verify(client, A)
    for headers in ({}, H(A), H(B), {'X-Clef-Account': A}):
        assert pool_order(rank(client, headers=headers)) == BASELINE
    board_ = client.get(DAY, headers=H(A)).json()
    assert board_['affinity'] == {} and board_['lifted'] == [] and board_['feedback_picks'] == 0


def test_two_accounts_same_day_picks_stay_separate_and_apply_next_day(env):
    client, store = env
    verify(client, A)
    verify(client, B)
    client.put(PREVIOUS+'/decision/pastdesk000/pick', headers=H(A))
    shared = client.put(PREVIOUS+'/decision/pastother00/pick', headers=H(B)).json()
    assert shared['selected'] == 'pastother00'                  # shared board behaves as before
    assert 'picked_by' not in str(shared)
    assert pool_order(rank(client, DAY, H(A))) == A_AFTER        # A's pick survives B's later pick
    assert pool_order(rank(client, DAY, H(B))) == B_AFTER
    assert pool_order(rank(client, DAY)) == BASELINE
    assert client.get(PREVIOUS+'/board', headers=H(A)).json()['feedback_picks'] == 0  # not on the same day
    board_ = client.get(DAY+'/board', headers=H(A)).json()
    assert board_['lifted'] == ['deskorganiz'] and board_['feedback_picks'] == 1
    assert max(board_['affinity'].values()) <= today_feedback.MAX_BONUS


def test_revise_and_hold_apply_only_to_that_account(env):
    client, _ = env
    verify(client, A)
    verify(client, B)
    client.put(PREVIOUS+'/decision/pastdesk000/pick', headers=H(A))
    client.put(PREVIOUS+'/decision/pastother00/pick', headers=H(B))
    client.put(PREVIOUS+'/decision/pastdesk000/hold', headers=H(B))     # B holding A's pick changes nothing for A
    client.put(PREVIOUS+'/decision/pastother00/revise', headers=H(A))   # A revising B's pick changes nothing for B
    assert pool_order(rank(client, DAY, H(A))) == A_AFTER
    assert pool_order(rank(client, DAY, H(B))) == B_AFTER
    client.put(PREVIOUS+'/decision/pastdesk000/hold', headers=H(A))
    assert pool_order(rank(client, DAY, H(A))) == BASELINE              # no penalty, only no nudge
    assert pool_order(rank(client, DAY, H(B))) == B_AFTER
    client.put(PREVIOUS+'/decision/pastother00/revise', headers=H(B))
    assert pool_order(rank(client, DAY, H(B))) == BASELINE


def test_unset_and_unverified_requests_neither_read_nor_write(env, monkeypatch):
    client, store = env
    monkeypatch.setenv('CLOUDFLARE_ACCOUNT_ID', A)
    monkeypatch.setenv('CLOUDFLARE_API_TOKEN', 'token-a')
    verify(client, A)                                     # the same pair, sent by a tab, is trusted
    client.put(PREVIOUS+'/decision/pastdesk000/pick', headers=H(A))
    before = feedback_files(store)
    # Server fallback (no headers), account without token, wrong token and an unverified account.
    for headers in ({}, {'X-Clef-Account': A}, H(A, 'other-token'), H(B)):
        client.put(PREVIOUS+'/decision/pastother00/pick', headers=headers)
        client.put(PREVIOUS+'/decision/pastdesk000/hold', headers=headers)
        assert pool_order(rank(client, DAY, headers)) == BASELINE
    assert feedback_files(store) == before                # nothing written for them
    assert pool_order(rank(client, DAY, H(A))) == A_AFTER  # and A's history was not disturbed
    # A successful Clef call on the server's fallback credentials verifies nothing.
    assert client.post(DAY+'/review/deskorganiz').is_success
    assert len(list((store.root/'feedback-picks').glob('*/verified.json'))) == 1


def test_failed_clef_call_does_not_verify(env, monkeypatch):
    client, store = env
    def fail(*_):
        raise today.HTTPException(502, 'fail')
    monkeypatch.setattr(today, 'evaluate', fail)
    client.put(PREVIOUS+'/draft/own-'+'c'*32, json={'title': '검증'})
    assert client.post(PREVIOUS+'/review/own-'+'c'*32, headers=H('c'*32)).status_code == 502
    client.put(PREVIOUS+'/decision/pastdesk000/pick', headers=H('c'*32))
    assert feedback_files(store) == [] and pool_order(rank(client, DAY, H('c'*32))) == BASELINE


def test_batch_classification_with_tab_pair_verifies(env, monkeypatch):
    client, store = env
    refs = [{'video_id': 'zzzzzzzzzzz', 'title': '새 영상', 'description': ''}]
    monkeypatch.setattr(today, 'video_page', lambda q, t, seen, since: (refs, None))
    monkeypatch.setattr(today_batch, 'classify',
                        lambda rows, aud, *auth: {r['id']: dict(r, fit='high', reason='t', audience=aud) for r in rows})
    assert client.post('/today/2026-12-09/runs', json={'query': '정리', 'audience': AUDIENCE}, headers=H(A)).is_success
    client.put(PREVIOUS+'/decision/pastdesk000/pick', headers=H(A))
    assert pool_order(rank(client, DAY, H(A))) == A_AFTER


def test_feedback_write_failure_keeps_clef_results(env, monkeypatch):
    client, store = env
    (store.root/'feedback-picks').write_text('not a folder')          # every feedback write now fails
    client.put(PREVIOUS+'/draft/own-'+'a'*32, json={'title': '검증'})
    reviewed = client.post(PREVIOUS+'/review/own-'+'a'*32, headers=H(A))
    assert reviewed.is_success and reviewed.json()['review']
    refs = [{'video_id': 'zzzzzzzzzzz', 'title': '새 영상', 'description': ''}]
    monkeypatch.setattr(today, 'video_page', lambda q, t, seen, since: (refs, None))
    monkeypatch.setattr(today_batch, 'classify',
                        lambda rows, aud, *auth: {r['id']: dict(r, fit='high', reason='t', audience=aud) for r in rows})
    client.post('/today/2026-12-09/runs', json={'query': '정리', 'audience': AUDIENCE}, headers=H(A))
    run = client.get('/today/2026-12-09/board').json()
    assert run['run']['state'] == 'finished' and all(r.get('triage') for r in run['items'])
    assert client.put(PREVIOUS+'/decision/pastdesk000/pick', headers=H(A)).json()['selected'] == 'pastdesk000'
    assert pool_order(rank(client, DAY, H(A))) == BASELINE


def test_cached_review_does_not_verify(env, monkeypatch):
    client, store = env
    monkeypatch.setenv('CLOUDFLARE_ACCOUNT_ID', A)
    monkeypatch.setenv('CLOUDFLARE_API_TOKEN', 'server-token')
    client.put(PREVIOUS+'/draft/own-'+'a'*32, json={'title': '검증'})
    assert client.post(PREVIOUS+'/review/own-'+'a'*32).json()['review']  # reviewed with server credentials
    monkeypatch.setattr(today, 'evaluate', lambda *_: pytest.fail('cached review must not call Clef'))
    assert client.post(PREVIOUS+'/review/own-'+'a'*32, headers=H(A)).is_success
    assert not list(store.root.glob('feedback-picks/*/verified.json'))


def store_pick(store, account, day, title, channel='정리채널'):
    key = today_feedback.tab_key(type('R', (), {'headers': H(account)})())
    store.write_json(store.root/'feedback-picks'/key/(day+'.json'),
                     {'day': day, 'pick': {'id': 'old'+day.replace('-', ''), 'title': title,
                                           'source': {'description': '', 'credit': channel}}})


def test_history_window_and_invalid_account(env):
    client, store = env
    verify(client, A)
    store_pick(store, A, '2026-10-11', '작은 방 책상 정리 방법')       # 61 days earlier: outside
    assert pool_order(rank(client, DAY, H(A))) == BASELINE
    client.put(DAY+'/decision/hikingtrail/pick', headers=H(A))       # same day: next day on
    assert pool_order(rank(client, DAY, H(A))) == BASELINE
    assert client.get(NEXT+'/board', headers=H(A)).json()['feedback_picks'] == 1
    assert pool_order(rank(client, NEXT, H(A))) == BASELINE          # the made video itself gets no nudge
    key = today_feedback.tab_key(type('R', (), {'headers': H(A)})())
    (store.root/'feedback-picks'/key/'backup.json').write_text('{"pick":{"id":"x","title":"책상 정리"}}')
    store_pick(store, A, '2026-10-12', '작은 방 책상 정리 방법')       # exactly 60 days: inside
    assert pool_order(rank(client, DAY, H(A)))[0] == 'deskorganiz'
    assert pool_order(rank(client, DAY, H('not-a-clef-account'))) == BASELINE


def test_only_ten_latest_picks_count(env):
    client, store = env
    verify(client, A)
    store_pick(store, A, '2026-11-01', '작은 방 책상 정리 방법')
    for n in range(10):
        store_pick(store, A, f'2026-11-{n+2:02d}', f'캠핑 장비 {n}', channel='장비채널')
    board_ = client.get(DAY+'/board', headers=H(A)).json()
    assert board_['feedback_picks'] == 10 and pool_order(board_['rank']) == BASELINE


def test_bonus_is_capped_near_three_times_views():
    pick = {'id': 'pastdesk000', 'title': '작은 방 책상 정리 노하우', 'source': {'description': '', 'credit': '정리채널'}}
    same = row('deskorganiz', 'high', 0, '작은 방 책상 정리 노하우', '정리채널')
    # 10**0.5 = 3.16: 3200 views pass a 9999-view neighbour, 3100 views do not.
    for views, moves in ((3200, True), (3100, False)):
        rows = [row('morningrout', 'high', 9999, '출근 전 아침 루틴 만들기', '루틴채널'),
                dict(same, source=dict(same['source'], views=views))]
        order, bonuses = today_feedback.ranking(rows, AUDIENCE, [pick])
        assert bonuses == {'deskorganiz': today_feedback.MAX_BONUS}
        assert (order[0] == 'deskorganiz') is moves


def test_ranking_without_history_matches_screen_order():
    rows = [row(*p) for p in POOL] + [dict(row('stalefit000', 'high', 10**6, '다른 시청자', 'x'), triage=None)]
    order, bonuses = today_feedback.ranking(rows, AUDIENCE, [])
    assert order == BASELINE + ['stalefit000'] and bonuses == {}
