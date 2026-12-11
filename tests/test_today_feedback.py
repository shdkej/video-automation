"""A production pick nudges similar candidates for the same Clef account only."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from web import today, today_feedback
from web.studio import ProjectPatch, StudioStore, now

AUDIENCE = '1인 가구 직장인'
A, B = 'a'*32, 'b'*32
PREVIOUS, DAY = '/today/2026-12-10', '/today/2026-12-11'
# Fixed pool: (id, fit, views, title, channel)
POOL = [
    ('morningrout', 'high', 9000, '출근 전 아침 루틴 만들기', '루틴채널'),
    ('deskorganiz', 'high', 5000, '작은 방 책상 정리 노하우', '정리채널'),
    ('desklowview', 'high', 100, '책상 정리 전후 비교', '새채널'),
    ('deskvlogmed', 'medium', 100000, '책상 정리 브이로그', '브이채널'),
    ('cookinglow0', 'low', 50000, '캠핑 요리 모음', '캠핑채널'),
]
BASELINE = [p[0] for p in POOL]


def row(cid, fit, views, title, channel):
    source = {'video_id': cid, 'title': title, 'views': views, 'description': '', 'credit': channel}
    return {'id': cid, 'title': title, 'script': '', 'source': source, 'captions': '', 'status': 'pending',
            'review': None, 'previous': None, 'decision': '', 'imported_at': now(),
            'triage': {'fit': fit, 'reason': 'test', 'title': title, 'description': '', 'audience': AUDIENCE}}


def setup(tmp_path):
    store = StudioStore(tmp_path)
    store.write_json(tmp_path/'daily-picks'/'2026-12-11.json',
                     {'day': '2026-12-11', 'audience': AUDIENCE, 'items': [row(*p) for p in POOL], 'selected': None})
    store.write_json(tmp_path/'daily-picks'/'2026-12-10.json', {'day': '2026-12-10', 'audience': AUDIENCE, 'items': [
        row('pastdesk000', 'high', 7000, '작은 방 책상 정리 방법', '정리채널'),
        row('pastother00', 'high', 7000, '주말 등산 코스 추천', '산채널')], 'selected': None})
    app = FastAPI()
    app.include_router(today.create_router(store, ProjectPatch, now))
    return TestClient(app)


def rank(client, account=None):
    headers = {'X-Clef-Account': account} if account else {}
    return client.get(DAY+'/board', headers=headers).json()['rank']


@pytest.fixture(autouse=True)
def no_env_account(monkeypatch):
    monkeypatch.delenv('CLOUDFLARE_ACCOUNT_ID', raising=False)


def test_no_history_keeps_existing_order(tmp_path):
    client = setup(tmp_path)
    assert rank(client, A) == rank(client) == BASELINE
    board = client.get(DAY, headers={'X-Clef-Account': A}).json()
    assert board['rank'] == BASELINE and board['affinity'] == {} and board['feedback_picks'] == 0


def test_pick_lifts_similar_candidate_within_its_fit_group(tmp_path):
    client = setup(tmp_path)
    client.put(PREVIOUS+'/decision/pastdesk000/pick', headers={'X-Clef-Account': A})
    after = rank(client, A)
    # Similar high-fit video overtakes a higher-viewed unrelated one in the same group.
    assert after == ['deskorganiz', 'morningrout', 'desklowview', 'deskvlogmed', 'cookinglow0']
    board = client.get(DAY+'/board', headers={'X-Clef-Account': A}).json()
    assert set(board['affinity']) >= {'deskorganiz', 'desklowview', 'deskvlogmed'}
    assert board['lifted'] == ['deskorganiz'] and board['feedback_picks'] == 1
    assert max(board['affinity'].values()) <= today_feedback.MAX_BONUS
    # Fit stays primary: a similar medium video never passes high ones; a weak-view one is capped.
    assert after.index('deskvlogmed') == 3 and after.index('desklowview') > after.index('morningrout')


@pytest.mark.parametrize('decisions', [['revise'], ['hold'], ['revise', 'hold'], ['pick', 'hold'], ['pick', 'revise']])
def test_revise_and_hold_leave_order_unchanged(tmp_path, decisions):
    client = setup(tmp_path)
    for decision in decisions:
        client.put(PREVIOUS+'/decision/pastdesk000/'+decision, headers={'X-Clef-Account': A})
    assert rank(client, A) == BASELINE


def test_history_is_not_shared_between_accounts(tmp_path, monkeypatch):
    client = setup(tmp_path)
    client.put(PREVIOUS+'/decision/pastdesk000/pick', headers={'X-Clef-Account': A})
    assert rank(client, A) != BASELINE
    assert rank(client, B) == rank(client) == BASELINE
    # A pick made without any account is attributed to no one.
    client.put(PREVIOUS+'/decision/pastdesk000/pick')
    assert rank(client, A) == BASELINE
    monkeypatch.setenv('CLOUDFLARE_ACCOUNT_ID', B)
    client.put(PREVIOUS+'/decision/pastdesk000/pick')
    assert rank(client, B) == rank(client) != BASELINE and rank(client, A) == BASELINE


def test_latest_pick_replaces_and_unrelated_pick_does_not_lift(tmp_path):
    client = setup(tmp_path)
    client.put(PREVIOUS+'/decision/pastdesk000/pick', headers={'X-Clef-Account': A})
    client.put(PREVIOUS+'/decision/pastother00/pick', headers={'X-Clef-Account': A})
    assert rank(client, A) == BASELINE


def store_pick(tmp_path, day, title, key, decision='pick', channel='정리채널'):
    item = dict(row('old'+day.replace('-', ''), 'high', 1, title, channel), decision=decision, picked_by=key)
    StudioStore(tmp_path).write_json(tmp_path/'daily-picks'/(day+'.json'), {
        'day': day, 'audience': AUDIENCE, 'items': [item], 'selected': item['id'] if decision == 'pick' else None})


def test_history_window_same_day_and_invalid_account(tmp_path):
    client = setup(tmp_path)
    key = today_feedback.account_key(type('R', (), {'headers': {'X-Clef-Account': A}})())
    store_pick(tmp_path, '2026-10-11', '작은 방 책상 정리 방법', key)      # 61 days earlier: outside
    assert rank(client, A) == BASELINE
    client.put(DAY+'/decision/deskorganiz/pick', headers={'X-Clef-Account': A})  # same day: next day on
    assert rank(client, A) == BASELINE
    (tmp_path/'daily-picks'/'backup.json').write_text('{"selected":"x","items":[]}')
    store_pick(tmp_path, '2026-10-12', '작은 방 책상 정리 방법', key)      # exactly 60 days: inside
    assert rank(client, A)[0] == 'deskorganiz'
    assert rank(client, 'not-a-clef-account') == BASELINE


def test_only_ten_latest_picks_count(tmp_path):
    client = setup(tmp_path)
    key = today_feedback.account_key(type('R', (), {'headers': {'X-Clef-Account': A}})())
    store_pick(tmp_path, '2026-11-01', '작은 방 책상 정리 방법', key)
    for n in range(10):
        store_pick(tmp_path, f'2026-11-{n+2:02d}', f'주말 등산 코스 {n}', key, channel='산채널')
    board = client.get(DAY+'/board', headers={'X-Clef-Account': A}).json()
    assert board['feedback_picks'] == 10 and board['rank'] == BASELINE


def test_bonus_is_capped_near_three_times_views():
    pick = row('pastdesk000', 'high', 1, '작은 방 책상 정리 노하우', '정리채널')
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
