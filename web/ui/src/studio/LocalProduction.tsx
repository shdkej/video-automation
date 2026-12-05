import {useEffect, useState} from 'react';
import {studioApi, type LocalJob, type Project} from './api';

type Props = {
  project: Project;
  save: () => Promise<Project>;
  run: (label: string, task: () => Promise<void>) => Promise<void>;
  busy: boolean;
};

export function LocalProduction({project, save, run, busy}: Props) {
  const [direction, setDirection] = useState('');
  const [autoSearch,setAutoSearch] = useState(true);
  const [query, setQuery] = useState('');
  const [job, setJob] = useState<LocalJob | null>(null);
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  const [enabled, setEnabled] = useState(false);
  const [connected, setConnected] = useState(false);
  useEffect(() => {
    let alive=true;
    const refresh=async () => {
      try {
        const status=await studioApi.localStatus();
        if (alive) {setConnected(status.connected);setEnabled(status.enabled);}
      } catch { if (alive) setConnected(false); }
    };
    void refresh();const timer=setInterval(refresh,15000);
    return () => {alive=false;clearInterval(timer);};
  }, []);
  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const latest = await studioApi.localLatest(project.id);
        if (!alive) return;
        setJob(latest.job); setEnabled(latest.enabled); setError('');
        if (latest.job?.status === 'queued' || latest.job?.status === 'running') timer = setTimeout(refresh, 3000);
      } catch {
        if (alive) setError('제작 상태를 불러오지 못했습니다.');
      }
    }
    setJob(null); setError('');
    if (project.id) void refresh();
    return () => { alive = false; clearTimeout(timer); };
  }, [project.id, revision]);
  const active = job?.status === 'queued' || job?.status === 'running';
  function start() {
    void run('로컬 PC에 제작 요청 중', async () => {
      const saved = await save();
      const next = await studioApi.localStart(saved.id, direction.trim() || '이 대본으로 세로 릴스 편집 초안을 만들어 주세요.', query.trim(),autoSearch);
      setJob(next); setRevision(n => n+1);
    });
  }
  return <section className="studio-local" aria-labelledby="local-heading">
    <h2 id="local-heading">내 PC에서 릴스 만들기</h2>
    <p className="studio-muted" role="status">{connected?'내 PC 연결됨':'내 PC 응답 대기'}</p>
    <p>저장한 대본으로 Codex가 장면을 구성하고 성호가 낭독합니다. 사진·영상이 없으면 자막 카드로 편집 초안을 만듭니다.</p>
    <label className="studio-field"><span>제작 요청 <small>선택</small></span>
      <textarea value={direction} rows={2} maxLength={1800} disabled={active} placeholder="예: 첫 장면은 질문으로 시작해 주세요." onChange={e => setDirection(e.target.value)} /></label>
    <label><input type="checkbox" checked={autoSearch} disabled={active} onChange={e=>setAutoSearch(e.target.checked)} /> 작품·사물 이름으로 공개 이미지 찾기</label>
    {autoSearch && <label className="studio-field"><span>위키미디어 공개 검색어 <small>선택</small></span>
      <input maxLength={120} disabled={active} value={query} onChange={e=>setQuery(e.target.value)} placeholder="예: Braun SK 4" />
      <small>첨부가 없으면 입력한 검색어 또는 대본에서 찾은 공개 작품·사물 이름만 Commons에 보냅니다.</small></label>}
    <button className="studio-button" onClick={start} disabled={busy || active || !enabled || !project.script.trim() || project.script.trim().length>1200}>대본으로 제작 요청</button>
    {project.script.trim().length>1200 && <p>로컬 제작 대본은 1,200자 이내로 줄여 주세요.</p>}
    {!enabled && <p>서버에 로컬 워커 연결을 설정해 주세요.</p>}
    {error && <p role="alert">{error} <button onClick={() => setRevision(n => n+1)}>다시 확인</button></p>}
    {job && <div aria-live="polite">
      {job.status==='queued' && <p>내 PC의 워커 연결을 기다리고 있어요.</p>}
      {job.status==='running' && <p>장면 구성과 성호 녹음, 영상 제작을 진행 중입니다.</p>}
      {job.status==='failed' && <p>제작에 실패했습니다. 로컬 워커·성호 프로필·소재를 확인한 뒤 다시 요청해 주세요.</p>}
      {job.status==='done' && job.result && <>
        <h3>{job.result.title}</h3>
        {job.needs_media && <p>소재 확인 필요 · 대본으로 만든 자막 카드 초안입니다.</p>}
        <video controls playsInline preload="metadata" src={job.video} aria-label="로컬 제작 결과" />
        <div className="studio-row"><a href={job.video} download="reel.mp4">MP4 저장</a><a href={job.voice} download="voice.wav">성호 낭독 WAV</a></div>
        {!!job.sources?.length && <div><h4>사용한 자료</h4><ul>{job.sources.map(s=><li key={s.id}><a href={s.source_url} target="_blank" rel="noreferrer">{s.name}</a> · {s.credit} · {s.license}</li>)}</ul><p>실제 제품·인물과 일치하는지 게시 전에 확인해 주세요.</p></div>}
        <details><summary>장면 구성</summary><ol>{job.result.shots.map((s,i) => <li key={i}>{s.text} · {s.duration.toFixed(1)}초</li>)}</ol></details>
      </>}
    </div>}
  </section>;
}
