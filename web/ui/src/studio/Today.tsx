import {useEffect, useRef, useState} from 'react';
import {ArrowLeft, ArrowRight, Check, Film, Search} from 'lucide-react';
import type {Reference} from './api';
import './studio.css';
import './today.css';

type Source = Reference & {video_id: string; views: number | null; published: string};
type Review = {fit: string; click: string; risk: string; quote: string; scope: string; title: string; audience: string};
type Row = {id: string; title: string; script: string; source: Source|null; captions: string; status: string;
  decision: string; project?: string; imported_at: string; review: Review|null; previous: Review|null};
type Board = {day: string; audience: string; selected: string|null; items: Row[]};
const fits: Record<string,string> = {high:'먼저 볼 후보', medium:'제목 다듬기', low:'시청자 적합도 낮음'};
const statuses: Record<string,string> = {ready:'도입 자막 확보', absent:'공개 자막 없음', empty:'첫 30초 자막 없음',
  blocked:'YouTube가 자막 접근을 제한함', failed:'자막 요청 실패', pending:'자막 확인 전'};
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

function Candidate({row, picked, busy, onSave, onReview, onDecision, onCaption}:{
  row:Row; picked:boolean; busy:boolean;
  onSave:(title:string,script:string)=>void; onReview:()=>void; onDecision:(d:string)=>void; onCaption:()=>void;
}) {
  const [title,setTitle] = useState(row.title);
  const [script,setScript] = useState(row.script);
  const dirty = title.trim() !== row.title || script !== row.script;
  return <article className={'today-card'+(picked?' picked':'')}>
    <div className="today-cardhead">{row.source && <a href={row.source.url} target="_blank" rel="noreferrer" aria-label="YouTube에서 참고 영상 보기">
      {row.source.thumbnail && <img src={row.source.thumbnail} alt="" loading="lazy"/>}</a>}
      <div><small>{row.source ? row.source.credit : '직접 추가한 후보'}{row.source?.views != null && ' · 조회 '+row.source.views.toLocaleString('ko-KR')+'회'}</small>
        <h3>{row.title}</h3>{row.decision && <b>{picked?'✓ 오늘 만들 영상':actions[row.decision]}</b>}</div></div>
    {row.review && <ReviewText result={row.review}/>}
    <details><summary>원문·판정 확인 및 수정</summary>
      {row.source && <div className="today-origin"><a href={row.source.url} target="_blank" rel="noreferrer">원본 영상 ↗ {row.source.title}</a>
        <small>{row.source.published && '게시 '+row.source.published.slice(0,10)+' · '}수집 {new Date(row.imported_at).toLocaleString('ko-KR')}</small>
        <span>{statuses[row.status]}</span>{row.captions && <blockquote>{row.captions}</blockquote>}
        {row.status !== 'ready' && <button disabled={busy} onClick={onCaption}>자막 다시 확인</button>}</div>}
      <label>내 영상 제목<input value={title} maxLength={180} onChange={e=>setTitle(e.target.value)}/></label>
      <label>내 대본 또는 자막<textarea rows={3} maxLength={12000} value={script} onChange={e=>setScript(e.target.value)}/></label>
      <button disabled={busy || !dirty || !title.trim()} onClick={()=>onSave(title.trim(),script)}>수정 저장</button>
      {row.previous && <div><small>이전 판정 · {row.previous.audience} · {row.previous.title}</small><ReviewText result={row.previous}/></div>}
    </details>
    <div className="today-buttons"><button disabled={busy || dirty || !!row.review} onClick={onReview}>{row.review?'검토 완료':'Clef로 검토'}</button>
      <button disabled={busy || dirty || picked} className="today-primary" onClick={()=>onDecision('pick')}>{picked?'오늘의 선택':'이 영상으로 결정'}</button>
      {['revise','hold'].map(d=><button key={d} disabled={busy || dirty || row.decision===d} onClick={()=>onDecision(d)}>{actions[d]}</button>)}</div>
  </article>;
}

export function Today() {
  const initial = new URLSearchParams(location.search).get('day') || today;
  const day = /^\d{4}-\d{2}-\d{2}$/.test(initial) ? initial : today;
  const [board,setBoard] = useState<Board|null>(null);
  const [query,setQuery] = useState('');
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
  useEffect(()=>{let active=true; api<Board>(day).then(b=>{if(active){setBoard(b);setAudience(b.audience);}})
    .catch(e=>{if(active)setError(e.message);});return ()=>{active=false;};},[day]);
  const refresh = async () => setBoard(await api<Board>(day));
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
  async function review(rows:Row[]) {
    await saveAudience();
    const headers:Record<string,string>={};
    if(account.trim()) headers['X-Clef-Account']=account.trim();
    if(token.trim()) headers['X-Clef-Token']=token.trim();
    const failures=new Set<string>();
    await parallel(rows, async row=>{
      try {merge(await api<Row>(day,'/review/'+row.id,'POST',undefined,headers));}
      catch(e){failures.add(e instanceof Error?e.message:'판정 실패');}
    });
    if(failures.size) throw Error([...failures].join(' '));
  }
  const picked=board?.items.find(r=>r.id===board.selected);
  const ranked=[...(board?.items??[])].sort((a,b)=>{
    const rank=(r:Row)=>({high:0,medium:1,low:2}[r.review?.fit??'']??3);
    return rank(a)-rank(b) || (b.source?.views??0)-(a.source?.views??0);
  });
  return <main className="studio-app today">
    <nav><a className="studio-brand" href="/"><Film size={19}/> REEL ROOM</a><a href="/"><ArrowLeft size={14}/> 제작 스튜디오</a></nav>
    <header><label className="today-date">선택 날짜 <input aria-label="선택 날짜" type="date" value={day} onChange={e=>{if(e.target.value)location.href='?mode=today&day='+e.target.value;}}/></label>
      <h1>오늘 만들 영상 고르기</h1></header>
    {picked && <aside className="today-selection"><div><small><Check size={15}/> 오늘의 선택</small><h2>{picked.title}</h2></div>
      <a href={'/?project='+picked.project}>스튜디오에서 열기 <ArrowRight size={16}/></a></aside>}
    <section className="today-search"><form onSubmit={e=>{e.preventDefault();void run('영상 검색 중',async()=>{
      const rows=await api<Row[]>(day,'/search','POST',{query});await refresh();
      setMessage(rows.length?'참고 영상 '+rows.length+'편을 확인했어요.':'최근 90일에 맞는 영상이 없어요. 다른 검색어로 찾아보세요.');
      void captions(rows.filter(r=>r.status!=='ready'));
    });}}><label htmlFor="today-query">어떤 주제를 찾아볼까요?</label><div className="today-inputrow"><input id="today-query" value={query} maxLength={180} onChange={e=>setQuery(e.target.value)} placeholder="예: 작은 집 책상 정리"/><button className="today-primary" disabled={!board || !!busy || captionWork || !query.trim()}><Search size={16}/> 영상 가져오기</button></div>
      <small>YouTube · 최근 90일 · 조회수 순 최대 6편 · 도입 자막 자동 확인</small></form>
      <form onSubmit={e=>{e.preventDefault();void run('시청자 저장 중',saveAudience);}}><label htmlFor="today-audience">누가 볼 영상인가요?</label><div className="today-inputrow"><input id="today-audience" value={audience} maxLength={180} onChange={e=>setAudience(e.target.value)} placeholder="예: 좁은 책상에서 재택근무하는 사람"/><button disabled={!board || !!busy || !audience.trim() || audience.trim()===board.audience}>저장</button></div></form></section>
    <section className="today-list"><div className="today-listhead"><h2>영상 후보 <small>{ranked.length}</small></h2>
      <button disabled={!!busy || captionWork || !ranked.length} onClick={()=>void run('Clef 검토 중',()=>review(ranked))}>후보 함께 검토</button></div>
      <details><summary>내 아이디어 직접 추가</summary><form className="today-inputrow" onSubmit={e=>{e.preventDefault();void run('후보 저장 중',async()=>{
        const key='own-'+crypto.randomUUID().replaceAll('-','');merge(await api<Row>(day,'/draft/'+key,'PUT',{title:manual}));setManual('');
      });}}><input aria-label="새 후보 제목" maxLength={180} value={manual} onChange={e=>setManual(e.target.value)} placeholder="내가 만들 영상의 제목"/><button disabled={!board || !!busy || !manual.trim()}>추가</button></form></details>
      <details><summary>Clef 연결</summary><label>Cloudflare 계정 ID<input value={account} autoComplete="off" onChange={e=>setAccount(e.target.value)}/></label>
        <label>Workers AI API 토큰<input type="password" autoComplete="off" value={token} onChange={e=>setToken(e.target.value)}/></label><small>서버에 연결 설정이 있으면 비워 두세요. 입력한 값은 현재 탭에서만 사용합니다.</small></details>
      <p role="status">{busy || (captionWork?'도입 자막 확인 중…':message)}</p>{error && <p role="alert">{error}</p>}
      {!ranked.length && <p>{board?'주제를 검색하거나 내 아이디어를 추가하세요.':'후보를 불러오는 중…'}</p>}
      <div className="today-grid">{ranked.map(row=><Candidate key={row.id} row={row} picked={row.id===board?.selected} busy={!!busy}
        onCaption={()=>void captions([row])} onReview={()=>void run('Clef 검토 중',()=>review([row]))}
        onSave={(title,script)=>void run('수정 저장 중',async()=>merge(await api<Row>(day,'/draft/'+row.id,'PUT',{title,script})))}
        onDecision={d=>void run('선택 저장 중',async()=>{if(audience.trim()!==board?.audience && audience.trim())await saveAudience();
          setBoard(await api<Board>(day,'/decision/'+row.id+'/'+d,'PUT'));})}/>)}</div></section></main>;
}
