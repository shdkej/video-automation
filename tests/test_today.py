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


def test_hundred_search_paginates_and_deduplicates(monkeypatch):
    def video(n):
        return {'id':{'videoId': f'{n:011d}'}, 'snippet':{'title':str(n)}}
    calls=[]
    def get(client, url, params):
        calls.append(params)
        if url.endswith('/search'):
            if 'pageToken' not in params:
                return {'items':[video(n) for n in range(50)],'nextPageToken':'next'}
            assert params['pageToken']=='next'
            return {'items':[video(n) for n in range(49,99)]}
        return {'items':[{'id':i, 'snippet':{'description':'공개 설명'}} for i in params['id'].split(',')]}
    monkeypatch.setenv('GOG_YOUTUBE_API_KEY','test')
    monkeypatch.setattr(today.studio_ai,'_json_get',get)
    rows=today.search_videos('영상')
    assert len(rows)==len({r['video_id'] for r in rows})==99
    assert [len(p['id'].split(',')) for p in calls if 'id' in p] == [50,49]
    assert all(r['description']=='공개 설명' for r in rows)


def test_batch_partial_failure_resume_cache_and_legacy(tmp_path, monkeypatch):
    from web import today_batch
    c=client_for(tmp_path)
    refs=[{'title':f'영상 {n}','video_id':f'{n:011d}','description':'공개 설명'} for n in range(100)]
    monkeypatch.setattr(today,'video_page',lambda q,t,seen,since: (refs[50:],None) if t else (refs[:50],'next'))
    calls=[]
    def classify(rows,aud,*auth):
        calls.append(len(rows))
        return {r['id']:dict(r,fit='medium',reason='test',audience=aud) for r in rows
                if not (r['id']==refs[0]['video_id'] and len(rows)>1)}
    monkeypatch.setattr(today_batch,'classify',classify)
    monkeypatch.setenv('CLOUDFLARE_ACCOUNT_ID','a'*32)
    monkeypatch.setenv('CLOUDFLARE_API_TOKEN','test')
    c.put(DAY+'/draft/'+OWN,json={'title':'이미 있던 후보'})
    c.put(DAY+'/decision/'+OWN+'/pick')
    payload={'audience':'시청자','query':'주제'}
    assert c.post(DAY+'/runs',json=payload).is_success
    b=c.get(DAY+'/board').json();run=b['run']
    assert b['selected']==OWN and len(b['items'])==101
    assert calls==[25]*4 and run['failed']==[refs[0]['video_id']] and run['state']=='finished'
    assert sum(bool(r.get('triage')) for r in b['items'])==99
    assert c.post(DAY+'/runs/'+run['id']+'/resume').is_success
    b=c.get(DAY+'/board').json()
    assert b['run']['failed']==[] and b['run']['reused']==99 and calls[-1]==1
    assert sum(bool(r.get('triage')) for r in b['items'])==100
    assert c.post(DAY+'/runs',json=payload).json()['run']['reused']==50
    assert c.get(DAY+'/board').json()['run']['reused']==100
    assert len(calls)==5
    assert c.post(DAY+'/runs',json=dict(payload,audience='새 시청자')).is_success
    assert len(calls)==9


def test_first_page_classification_overlaps_next_page_and_recovers(tmp_path, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from fastapi import HTTPException
    from web import today_batch

    refs=[dict(video_id=f'{i:011d}',title=f'영상{i}',description='소개') for i in range(100)]
    second_started=threading.Event()
    first_classified=threading.Event()
    release_page=threading.Event()

    def fetch_page(query,token,seen,since):
        if not token:
            return refs[:50],'page2'
        assert len(seen)==50
        second_started.set()
        assert release_page.wait(5)
        raise HTTPException(502,'페이지 수집 실패')

    def classify(rows,aud,*auth):
        assert second_started.wait(5)
        first_classified.set()
        return {r['id']:dict(r,fit='high',reason='test',audience=aud) for r in rows}

    monkeypatch.setattr(today,'video_page',fetch_page)
    monkeypatch.setattr(today_batch,'classify',classify)
    monkeypatch.setenv('CLOUDFLARE_ACCOUNT_ID','a'*32)
    monkeypatch.setenv('CLOUDFLARE_API_TOKEN','test')
    client=client_for(tmp_path)
    with ThreadPoolExecutor(max_workers=1) as pool:
        request=pool.submit(client.post,DAY+'/runs',json={'query':'정리','audience':'1인 가구'})
        try:
            assert second_started.wait(5) and first_classified.wait(5)
            halfway=client.get(DAY+'/board').json()['run']
            assert len(halfway['ids'])==50 and halfway['next_page']=='page2'
            assert halfway['state']=='running'
        finally:
            release_page.set()
        assert len(request.result().json()['run']['ids'])==50

    board=client.get(DAY+'/board').json()
    assert board['run']['state']=='partial' and board['run']['collection_error']
    assert sum('triage' in row for row in board['items'])==50
    monkeypatch.setattr(today,'video_page',lambda q,t,seen,since:(refs[50:],None))
    client.post(DAY+'/runs/'+board['run']['id']+'/resume')
    final=client.get(DAY+'/board').json()
    assert final['run']['state']=='finished' and final['run']['reused']==50
    assert not final['run']['next_page'] and not final['run']['collection_error']
    assert len(final['run']['ids'])==sum('triage' in r for r in final['items'])==100
