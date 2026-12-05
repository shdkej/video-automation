import {useEffect, useRef, useState} from 'react';
import {ArrowLeft, ArrowRight, Check, Film, Search} from 'lucide-react';
import type {Reference} from './api';
import './studio.css';
import './today.css';

type Source = Reference & {video_id: string; views: number | null; published: string; description?:string};
type Review = {fit: string; click: string; risk: string; quote: string; scope: string; title: string; audience: string};
type Row = {id: string; title: string; script: string; source: Source|null; captions: string; status: string;
  triage?: {fit:string;reason:string;title:string;description:string;audience:string}; decision: string; project?: string; imported_at: string; review: Review|null; previous: Review|null};
type Batch = {id:string; query:string; audience:string; started_at:string; finished_at:string|null; ids:string[]; failed:string[]; working:string[]; reused:number; state:string};
type Board = {run?:Batch; day: string; audience: string; selected: string|null; items: Row[]};
const fits: Record<string,string> = {high:'우선 검토', medium:'각도 수정', low:'우선순위 낮음'};
const statuses: Record<string,string> = {ready:'도입 자막 확보', absent:'공개 자막 없음', empty:'첫 30초 자막 없음',
  blocked:'YouTube가 자막 접근을 제한함', failed:'자막 요청 실패', pending:'자막 확인 전'};
const criteria:Record<string,string> = {high:'시청자에게 볼 이유가 분명한 후보',medium:'시청자의 상황이나 얻을 점을 좁혀야 하는 후보',low:'시청자와 거리가 있거나 판단 근거가 부족한 후보'};
function classification(row:Row, audience:string) {
  const t=row.triage;
  return t && t.title===row.title && t.audience===audience && t.description===(row.source?.description??'') ? t : undefined;
}
const actions: Record<string,string> = {pick:'제작', revise:'수정', hold:'보류'};
const today = new Intl.DateTimeFormat('sv-SE', {timeZone:'Asia/Seoul'}).format(new Date());

async function api<T>(day: string, path = '', method = 'GET', data?: unknown, headers?: Record<string,string>): Promise<T> {
  const res = await fetch('/api/studio/today/'+day+path, {method, headers:{'Content-Type':'application/json', ...headers},
    body:data === undefined ? undefined : JSON.stringify(data)});
  if (!res.ok) {
    const detail = (await res.json().catch(() => ({}))).detail;
    throw Error(typeof detail === 'string' ? detail : '요청을 마치지 못했어요. 다시 시도해 주세요.');
  }
  return res.json();
}

async function parallel<T>(items:T[], work:(item:T)=>Promise<void>) {
  const queue = [...items];
  await Promise.all(Array.from({length:Math.min(3, queue.length)}, async () => {
    while (queue.length) await work(queue.shift()!);
  }));
}

function ReviewText({result}:{result: Review}) {
  return <div className="today-verdict"><strong>{fits[result.fit]}</strong><span>{result.scope} 기준 · {result.click}</span>
    {result.risk && <span>{result.risk}</span>}{result.quote && <blockquote>{result.quote}</blockquote>}</div>;
}

function Candidate({row, audience, picked, busy, onSave, onReview, onDecision, onCaption}:{
  row:Row; audience:string; picked:boolean; busy:boolean;
  onSave:(title:string,script:string)=>void; onReview:()=>void; onDecision:(d:string)=>void; onCaption:()=>void;
}) {
  const [title,setTitle] = useState(row.title);
  const [script,setScript] = useState(row.script);
  const dirty = title.trim() !== row.title || script !== row.script;
  const triage=classification(row,audience);
  return <article className={'today-card'+(picked?' picked':'')}>
    <div className="today-cardhead">{row.source && <a href={row.source.url} target="_blank" rel="noreferrer" aria-label="YouTube에서 참고 영상 보기">
      {row.source.thumbnail && <img src={row.source.thumbnail} alt="" loading="lazy"/>}</a>}
      <div><small>{row.source ? row.source.credit : '직접 추가한 후보'}{row.source?.views != null && ' · 조회 '+row.source.views.toLocaleString('ko-KR')+'회'}</small>
        <h3>{row.title}</h3>{row.decision && <b>{picked?'✓ 오늘 만들 영상':actions[row.decision]}</b>}</div></div>
    {triage && <div className="today-verdict"><strong>Clef · {fits[triage.fit]}</strong><span>{triage.reason}</span>
      <small>{triage.description?'제목·공개 설명':'제목'} 기준</small></div>}
    {row.review && <ReviewText result={row.review}/>}
    <details><summary>원문·판정 확인 및 수정</summary>
      {row.source && <div className="today-origin"><a href={row.source.url} target="_blank" rel="noreferrer">원본 영상 ↗ {row.source.title}</a>
        <small>{row.source.published && '게시 '+row.source.published.slice(0,10)+' · '}수집 {new Date(row.imported_at).toLocaleString('ko-KR')}</small>
        {row.source.description && <p>{row.source.description}</p>}<span>{statuses[row.status]}</span>{row.captions && <blockquote>{row.captions}</blockquote>}
        {row.status !== 'ready' && <button disabled={busy} onClick={onCaption}>자막 다시 확인</button>}</div>}
      <label>내 영상 제목<input value={title} maxLength={180} onChange={e=>setTitle(e.target.value)}/></label>
      <label>내 대본 또는 자막<textarea rows={3} maxLength={12000} value={script} onChange={e=>setScript(e.target.value)}/></label>
      <button disabled={busy || !dirty || !title.trim()} onClick={()=>onSave(title.trim(),script)}>수정 저장</button>
      {row.previous && <div><small>이전 판정 · {row.previous.audience} · {row.previous.title}</small><ReviewText result={row.previous}/></div>}
    </details>
    <div className="today-buttons"><button disabled={busy || dirty || !!row.review} onClick={onReview}>{row.review?'개별 검토 완료':'도입부 개별 검토'}</button>
      <button disabled={busy || dirty || picked} className="today-primary" onClick={()=>onDecision('pick')}>{picked?'오늘의 선택':'이 영상으로 결정'}</button>
      {['revise','hold'].map(d=><button key={d} disabled={busy || dirty || row.decision===d} onClick={()=>onDecision(d)}>{actions[d]}</button>)}</div>
  </article>;
}

export function Today() {
  const initial = new URLSearchParams(location.search).get('day') || today;
  const day = /^\d{4}-\d{2}-\d{2}$/.test(initial) ? initial : today;
  const [board,setBoard] = useState<Board|null>(null);
  const [query,setQuery] = useState('');
  const [filter,setFilter] = useState('all');
  const [history,setHistory] = useState(false);
  const [manual,setManual] = useState('');
  const [audience,setAudience] = useState('');
  const [account,setAccount] = useState('');
  const [token,setToken] = useState('');
  const [busy,setBusy] = useState('');
  const locked = useRef(false);
  const [message,setMessage] = useState('');
  const [error,setError] = useState('');
  const [captionWork,setCaptionWork] = useState(false);
  const captionLock = useRef(false);
  useEffect(()=>{let active=true; api<Board>(day,'/board').then(b=>{if(active){setBoard(b);setAudience(b.audience);setQuery(b.run?.query??'');}})
    .catch(e=>{if(active)setError(e.message);});return ()=>{active=false;};},[day]);
  const batch=board?.run;
  const processing=batch?.state==='running';
  useEffect(()=>{
    if(!processing) return;
    let stopped=false;
    let timer:ReturnType<typeof setTimeout>;
    const poll=async()=>{
      try {const latest=await api<Board>(day,'/board');if(!stopped){setBoard(latest);setError('');}}
      catch {if(!stopped)setError('진행 상황을 불러오지 못했어요. 다시 연결하고 있습니다.');}
      if(!stopped) timer=setTimeout(poll,1000);
    };
    timer=setTimeout(poll,500);
    return ()=>{stopped=true;clearTimeout(timer);};
  },[day,batch?.id,processing]);
  function merge(row:Row) {
    setBoard(b=>b && {...b,items:[...b.items.filter(i=>i.id!==row.id),row].sort((a,z)=>a.imported_at.localeCompare(z.imported_at))});
  }
  async function run(label:string, task:()=>Promise<void>) {
    if (locked.current) return;
    locked.current=true;setBusy(label);setError('');setMessage('');
    try {await task();} catch(e){setError(e instanceof Error?e.message:'연결을 확인해 주세요.');}
    finally {locked.current=false;setBusy('');}
  }
  async function captions(rows:Row[]) {
    if (captionLock.current) return;
    captionLock.current=true;setCaptionWork(true);
    try {await parallel(rows, async row=>{
      try {const updated=await api<Row>(day,'/captions/'+row.id,'POST');
        setBoard(b=>b && {...b,items:b.items.map(i=>i.id===row.id?{...i,status:updated.status,captions:updated.captions,
          review:updated.review,previous:updated.previous}:i)});}
      catch(e){setError(e instanceof Error?e.message:'자막 확인 실패');}
    });} finally {captionLock.current=false;setCaptionWork(false);}
  }
  async function saveAudience() {
    if (!audience.trim()) throw Error('누구를 위한 영상인지 먼저 입력해 주세요.');
    if (audience.trim()!==board?.audience) setBoard(await api<Board>(day,'/audience','PUT',{audience}));
  }
  function clefHeaders() {
    const headers:Record<string,string>={};
    if(account.trim()) headers['X-Clef-Account']=account.trim();
    if(token.trim()) headers['X-Clef-Token']=token.trim();
    return headers;
  }
  async function review(rows:Row[]) {
    if(!board?.run) await saveAudience();
    const headers=clefHeaders();
    const failures=new Set<string>();
    await parallel(rows, async row=>{
      try {
        if(row.source && !row.script && row.status==='pending') merge(await api<Row>(day,'/captions/'+row.id,'POST'));
        merge(await api<Row>(day,'/review/'+row.id,'POST',undefined,headers));
      }
      catch(e){failures.add(e instanceof Error?e.message:'판정 실패');}
    });
    if(failures.size) throw Error([...failures].join(' '));
  }
  const picked=board?.items.find(r=>r.id===board.selected);
  const ids=new Set(batch?.ids);
  const scopeAudience=board?.audience??'';
  const rows=board?.items??[];
  const lastRows=batch?rows.filter(r=>ids.has(r.id)):rows;
  const scoped=history?rows:lastRows;
  const counts:Record<string,number>={high:0,medium:0,low:0,pending:0};
  scoped.forEach(row=>counts[classification(row,scopeAudience)?.fit??'pending']++);
  const done=lastRows.filter(r=>classification(r,scopeAudience)).length;
  const missing=lastRows.length-done;
  const failed=batch?.failed.length??0;
  const ranked=scoped.filter(r=>filter==='all' || (classification(r,scopeAudience)?.fit??'pending')===filter)
    .sort((a,b)=>{
      const rank=(r:Row)=>({high:0,medium:1,low:2}[classification(r,scopeAudience)?.fit??'']??3);
      return rank(a)-rank(b) || (b.source?.views??0)-(a.source?.views??0);
    });
  async function start() {
    setFilter('all');setHistory(false);
    setBoard(await api<Board>(day,'/runs','POST',{query,audience},clefHeaders()));
  }
  return <main className="studio-app today">
    <nav><a className="studio-brand" href="/"><Film size={19}/> REEL ROOM</a><a href="/"><ArrowLeft size={14}/> 제작 스튜디오</a></nav>
    <header><label className="today-date">선택 날짜 <input aria-label="선택 날짜" type="date" value={day} onChange={e=>{if(e.target.value)location.href='?mode=today&day='+e.target.value;}}/></label>
      <h1>오늘 만들 영상 고르기</h1></header>
    {picked && <aside className="today-selection"><div><small><Check size={15}/> 오늘의 선택</small><h2>{picked.title}</h2></div>
      <a href={'/?project='+picked.project}>스튜디오에서 열기 <ArrowRight size={16}/></a></aside>}
    <form className="today-search" onSubmit={e=>{e.preventDefault();void run('YouTube에서 영상 찾는 중…',start);}}>
      <label>찾을 주제<input value={query} maxLength={180} required onChange={e=>setQuery(e.target.value)} placeholder="예: 작은 집 책상 정리"/></label>
      <label>대상 시청자<input value={audience} maxLength={180} required onChange={e=>setAudience(e.target.value)} placeholder="예: 좁은 책상에서 재택근무하는 사람"/></label>
      <div className="today-submit"><button className="today-primary" disabled={!board || !!busy || processing || !query.trim() || !audience.trim()}><Search size={16}/>영상 최대 100편 찾아 분류</button>
      <small>최근 90일 · 조회수 순 수집 · Clef가 제목과 공개 설명으로 시청자 적합도를 분류합니다.</small></div></form>
    <section className="today-list">
      <h2>{batch?'시청자 적합도 분류':'어떻게 분류하나요?'}</h2>
      {batch && <div className="today-receipt" aria-live="polite"><b>{batch.query} · {batch.audience}</b>
        <span>영상 {lastRows.length}편 수집 · {done}편 분류 완료{failed>0 && ' · '+failed+'편 실패'}
        {processing && ' · '+batch.working.length+'편 처리 중 · '+Math.max(0,missing-failed-batch.working.length)+'편 대기'}</span>
        {processing && <progress value={done+failed} max={Math.max(1,lastRows.length)}/>}
        {batch.state==='interrupted' && <span>서버 재시작으로 작업이 중단됐어요.</span>}
        {!processing && missing>0 && <button disabled={!!busy} onClick={()=>void run('미분류 후보 재시도 중',async()=>{
          setBoard(await api<Board>(day,'/runs/'+batch.id+'/resume','POST',undefined,clefHeaders()));
        })}>남은 {missing}편 분류하기</button>}
        {lastRows.length===0 && <span>검색 결과가 없어요. 더 넓은 주제로 찾아보세요.</span>}
        {batch.reused>0 && <small>같은 시청자·같은 원문으로 분류한 {batch.reused}편의 결과를 재사용했어요.</small>}
        {batch.finished_at && <small>{new Date(batch.finished_at).toLocaleTimeString('ko-KR')} 작업 종료</small>}</div>}
      <div className="today-groups">{Object.entries(fits).map(([key,name])=><button key={key} aria-pressed={filter===key} disabled={!scoped.length} onClick={()=>setFilter(filter===key?'all':key)}>
        <strong>{name}{scoped.length>0 && ' · '+counts[key]+'편'}</strong><small>{criteria[key]}</small></button>)}</div>
      <div className="today-listhead"><h2>{filter==='all'?'영상 후보':fits[filter]??'미분류'} <small>{ranked.length}편</small></h2>
        <div className="today-buttons">{filter!=='all' && <button onClick={()=>setFilter('all')}>전체 보기</button>}
        {counts.pending>0 && <button onClick={()=>setFilter('pending')}>미분류 {counts.pending}편</button>}
        {batch && rows.length>lastRows.length && <button onClick={()=>{setHistory(!history);setFilter('all');}}>{history?'이번 검색만 보기':'이 날짜의 전체 후보'}</button>}</div></div>
      <details><summary>내 아이디어 직접 추가</summary><form className="today-inputrow" onSubmit={e=>{e.preventDefault();void run('후보 저장 중',async()=>{
        const key='own-'+crypto.randomUUID().replaceAll('-','');merge(await api<Row>(day,'/draft/'+key,'PUT',{title:manual}));setManual('');setFilter('all');setHistory(true);
      });}}><input aria-label="새 후보 제목" maxLength={180} value={manual} onChange={e=>setManual(e.target.value)} placeholder="내가 만들 영상의 제목"/><button disabled={!board || !!busy || !manual.trim()}>추가</button></form></details>
      <details><summary>Clef 연결</summary><label>Cloudflare 계정 ID<input value={account} autoComplete="off" onChange={e=>setAccount(e.target.value)}/></label>
        <label>Workers AI API 토큰<input type="password" autoComplete="off" value={token} onChange={e=>setToken(e.target.value)}/></label><small>서버에 연결 설정이 있으면 비워 두세요. 입력한 값은 현재 탭에서만 사용합니다.</small></details>
      <p role="status">{busy || (captionWork?'도입 자막 확인 중…':message)}</p>{error && <p role="alert">{error}</p>}
      {!ranked.length && <p>{!board?'후보를 불러오는 중…':filter!=='all'?'이 그룹에 해당하는 후보가 없습니다.':!batch?'주제와 대상 시청자를 입력해 첫 분류를 시작하세요.':''}</p>}
      <div className="today-grid">{ranked.map(row=><Candidate key={row.id} row={row} audience={scopeAudience} picked={row.id===board?.selected} busy={!!busy || processing}
        onCaption={()=>void captions([row])} onReview={()=>void run('Clef 검토 중',()=>review([row]))}
        onSave={(title,script)=>void run('수정 저장 중',async()=>merge(await api<Row>(day,'/draft/'+row.id,'PUT',{title,script})))}
        onDecision={d=>void run('선택 저장 중',async()=>{if(!board?.run && audience.trim()!==board?.audience && audience.trim())await saveAudience();
          setBoard(await api<Board>(day,'/decision/'+row.id+'/'+d,'PUT'));})}/>)}</div></section></main>;
}
