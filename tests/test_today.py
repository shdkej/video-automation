from fastapi import FastAPI
from fastapi.testclient import TestClient
from web import today
from web.studio import StudioStore, ProjectPatch, now


def client_for(root):
    app = FastAPI()
    app.include_router(today.create_router(StudioStore(root), ProjectPatch, now))
    return TestClient(app)


DAY = '/today/2026-12-06'
OWN = 'own-'+'a'*32


def test_daily_lifecycle(tmp_path, monkeypatch):
    client = client_for(tmp_path)
    ref = {'video_id':'abcdefghijk', 'title':'원본 제목', 'url':'https://www.youtube.com/watch?v=abcdefghijk'}
    monkeypatch.setattr(today, 'search_videos', lambda query: [ref])
    monkeypatch.setattr(today, 'fetch_captions', lambda vid: ('ready', '참고 영상의 첫 문장'))
    for _ in range(2):
        assert client.post(DAY+'/search', json={'query':'작은 집'}).is_success
    assert len(client.get(DAY).json()['items']) == 1
    cid = ref['video_id']
    row = client.post(DAY+'/captions/'+cid).json()
    assert row['captions'] and not row['script']
    client.put(DAY+'/audience', json={'audience':'재택근무자'})
    assert client.post(DAY+'/review/'+cid).status_code == 503
    headers={'X-Clef-Account':'a'*32,'X-Clef-Token':'test-only'}
    def fake_evaluate(aud, row, *_):
        return {'title': row['title'], 'audience': aud}
    monkeypatch.setattr(today, 'evaluate', fake_evaluate)
    assert client.post(DAY+'/review/'+cid, headers=headers).json()['review']['title'] == ref['title']
    updated = client.put(DAY+'/draft/'+cid, json={'title':'내 제목', 'script':'내 도입'}).json()
    assert updated['source']['title'] == ref['title'] and updated['previous'] and updated['review'] is None
    client.post(DAY+'/review/'+cid, headers=headers)
    client.put(DAY+'/draft/'+OWN, json={'title':'다른 영상'})
    for selected in (cid, OWN, cid):
        b = client.put(DAY+'/decision/'+selected+'/pick').json()
        assert b['selected'] == selected
        assert sum(r['decision']=='pick' for r in b['items']) == 1
    assert len(list(tmp_path.glob('*/project.json'))) == 2
    project = StudioStore(tmp_path).read(b['items'][0]['project'])
    assert (project['script'],project['references'][0]['title']) == ('내 도입', '원본 제목')
    assert client_for(tmp_path).get(DAY).json() == b
    assert not client.get('/today/2026-12-07').json()['items']


def test_clef_choice_contract_and_source_scope(monkeypatch):
    class Response:
        def raise_for_status(self): pass
        def json(self): return {'result':{'answers': answers}}
    answers = {}
    def post(url, *, headers, json, timeout):
        assert url.endswith('/ai/run/@cf/cloudflare/clef')
        for q, spec in json['questions'].items():
            answers[q] = {'choice': next(iter(spec['criteria']))}
        return Response()
    monkeypatch.setattr(today.httpx, 'post', post)
    data = dict(title='제목', script='', captions='')
    for script, caption, scope, quote in [('', '', '제목',''),('', '원본 자막', '참고 영상 첫 30초','원본 자막'),
                                         ('내 문장','원본 자막','내 대본 도입부','내 문장')]:
        out = today.evaluate('시청자',dict(data,script=script,captions=caption),'a'*32,'test')
        assert (out['scope'],out['quote']) == (scope,quote)
        assert bool(out['risk']) == bool(quote)


def test_youtube_search_joins_stats_in_one_request(monkeypatch):
    calls = []
    vid='abcdefghijk'
    def get(client, url, params):
        calls.append(params)
        if url.endswith('/search'):
            return {'items':[{'id':{'videoId':vid},'snippet':{'title':'참고 &amp; 원본','channelTitle':'채널'}}]}
        return {'items':[{'id':vid,'snippet':{'publishedAt':'2026-12-01'},'statistics':{'viewCount':'101'}}]}
    monkeypatch.setenv('YOUTUBE_API_KEY','test')
    monkeypatch.setattr(today.studio_ai,'_json_get',get)
    row, = today.search_videos('채널')
    assert calls[0]['order']=='viewCount' and calls[1]['id']==vid
    assert row['title']=='참고 & 원본' and row['views']==101
