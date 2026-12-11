import {useEffect, useRef, useState} from 'react';
import {ArrowLeft, ArrowRight, Check, Search} from 'lucide-react';
import type {Reference} from './api';
import './studio.css';
import './today.css';

type Source = Reference & {video_id: string; views: number | null; published: string; description?:string};
type Review = {fit: string; click: string; risk: string; quote: string; scope: string; title: string; audience: string};
type Row = {id: string; title: string; script: string; source: Source|null; captions: string; status: string;
  triage?: {fit:string;reason:string;title:string;description:string;audience:string}; decision: string; project?: string; imported_at: string; review: Review|null; previous: Review|null};
type Batch = {next_page?:string|null;collection_error?:string|null;id:string; query:string; audience:string; started_at:string; finished_at:string|null; ids:string[]; failed:string[]; working:string[]; reused:number; state:string};
type Board = {run?:Batch; day: string; audience: string; selected: string|null; items: Row[]; rank?: string[]; affinity?: Record<string,number>; lifted?: string[]; feedback_picks?: number};
const fits: Record<string,string> = {high:'우선 검토', medium:'각도 수정', low:'우선순위 낮음'};
const statuses: Record<string,string> = {ready:'도입 자막 확보', absent:'공개 자막 없음', empty:'첫 30초 자막 없음',
  blocked:'YouTube가 자막 접근을 제한함', failed:'자막 요청 실패', pending:'자막 확인 전'};
const criteria:Record<string,string> = {high:'시청자에게 볼 이유가 분명한 후보',medium:'시청자의 상황이나 얻을 점을 좁혀야 하는 후보',low:'시청자와 거리가 있거나 판단 근거가 부족한 후보'};
function classification(row:Row, audience:string) {
  const t=row.triage;
  return t && t.title===row.title && t.audience===audience && t.description===(row.source?.description??'') ? t : undefined;
}
const actions: Record<string,string> = {pick:'제작', revise:'수정', hold:'보류'};
const number = (value:number) => value.toLocaleString('ko-KR');
type Edit = {title:string;script:string};
function Thumb({row}:{row:Row}) {
  const [broken,setBroken]=useState(false);
  if(!row.source?.thumbnail || broken) return <span className="thumb-fallback">{row.title.slice(0,12)}</span>;
  return <img src={row.source.thumbnail} alt="" onError={()=>setBroken(true)}/>;
}
function Meter({label,value,total,tone='',onClick,active=false}:{label:string;value:number;total:number;tone?:string;onClick?:()=>void;active?:boolean}) {
  const contents=<><span><span>{label}</span><b>{number(value)}</b></span><i><i style={{transform:'scaleX('+(total?value/total:0)+')'}}/></i></>;
  return onClick?<button type="button" className={'meter '+tone} aria-pressed={active} onClick={onClick}>{contents}</button>:<div className={'meter '+tone}>{contents}</div>;
}
// Feedback is per Clef account: send this tab's own account and token, never rely on the server's shared one.
const accountHeaders=(pair:string)=>{const [id,token]=pair.split('\n');return id&&token?{'X-Clef-Account':id,'X-Clef-Token':token}:undefined;};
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

function Candidate({row, audience, picked, busy, edit, viewRank, nudged=false, onEdit, onSave, onReview, onDecision, onCaption}:{
  row:Row; audience:string; picked:boolean; busy:boolean; edit:Edit;viewRank:{position:number;total:number}|null;nudged?:boolean;onEdit:(next:Edit)=>void;
  onSave:(title:string,script:string)=>void; onReview:()=>void; onDecision:(d:string)=>void; onCaption:()=>void;
}) {
  const {title,script}=edit;
  const dirty = title.trim() !== row.title || script !== row.script;
  const triage=classification(row,audience);
  return <article className="inspection">
    <div className="inspect-main"><div className="inspect-preview"><Thumb key={row.id} row={row}/>
      {row.source && <a href={row.source.url} target="_blank" rel="noreferrer">YouTube에서 보기 ↗</a>}</div>
      <div className="inspect-info"><h3>{row.title}</h3>
        <dl><dt>채널</dt><dd>{row.source?.credit || '직접 추가'}</dd>
        <dt>시청자 적합도</dt><dd>{triage?fits[triage.fit]:'미분류'}</dd>
        <dt>Clef 판정 근거</dt><dd>{triage?.reason || '분류 결과 대기'}</dd>
        <dt>평가 자료</dt><dd>{triage?.description?'제목과 공개 설명':'제목'}</dd>
        {row.source?.views!=null && <><dt>조회수</dt><dd>{number(row.source.views)}회{viewRank && <small className="rank-line">조회수 {viewRank.position}위 / {viewRank.total}편</small>}</dd></>}
        {row.source?.published && <><dt>게시일</dt><dd>{row.source.published.slice(0,10)}</dd></>}
        {nudged && <><dt>앞에 둔 이유</dt><dd>전에 ‘제작’으로 고른 영상과 비슷해 같은 적합도 안에서 조금 앞에 두었어요.</dd></>}
        {row.decision && <><dt>내 결정</dt><dd>{actions[row.decision]}</dd></>}</dl>
      </div></div>
    {row.review && <ReviewText result={row.review}/>}
    <details><summary>원문·판정 확인 및 수정</summary>
      {row.source && <div className="today-origin"><a href={row.source.url} target="_blank" rel="noreferrer">원본 영상 ↗ {row.source.title}</a>
        <small>{row.source.published && '게시 '+row.source.published.slice(0,10)+' · '}수집 {new Date(row.imported_at).toLocaleString('ko-KR')}</small>
        {row.source.description && <p>{row.source.description}</p>}<span>{statuses[row.status]}</span>{row.captions && <blockquote>{row.captions}</blockquote>}
        {row.status !== 'ready' && <button disabled={busy} onClick={onCaption}>자막 다시 확인</button>}</div>}
      <label>내 영상 제목<input value={title} maxLength={180} onChange={e=>onEdit({...edit,title:e.target.value})}/></label>
      <label>내 대본 또는 자막<textarea rows={3} maxLength={12000} value={script} onChange={e=>onEdit({...edit,script:e.target.value})}/></label>
      <button disabled={busy || !dirty || !title.trim()} onClick={()=>onSave(title.trim(),script)}>수정 저장</button>
      {row.previous && <div><small>이전 판정 · {row.previous.audience} · {row.previous.title}</small><ReviewText result={row.previous}/></div>}
    </details>
    <div className="today-buttons"><button disabled={busy || dirty || !!row.review} onClick={onReview}>{row.review?'개별 검토 완료':row.script || row.captions || row.status==='pending'?'도입부 검토':'제목 검토'}</button>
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
  const [focused,setFocused] = useState('');
  const [liveRun,setLiveRun] = useState('');
  const animated = useRef(new Set<string>());
  const [edits,setEdits] = useState<Record<string,Edit>>({});
  const [settings,setSettings] = useState(false);
  const inspector=useRef<HTMLElement>(null);
  const wall=useRef<HTMLElement>(null);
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
  const clefPair=/^[a-fA-F0-9]{32}$/.test(account.trim()) && /^[!-~]{1,512}$/.test(token.trim())?account.trim()+'\n'+token.trim():'';
  useEffect(()=>{let active=true; api<Board>(day,'/board','GET',undefined,accountHeaders(clefPair)).then(b=>{if(active){setBoard(b);setAudience(b.audience);setQuery(b.run?.query??'');if(b.run?.state==='running')setLiveRun(b.run.id);}})
    .catch(e=>{if(active)setError(e.message);});return ()=>{active=false;};},[day,clefPair]);
  const batch=board?.run;
  const processing=batch?.state==='running';
  useEffect(()=>{
    if(!processing) return;
    let stopped=false;
    let timer:ReturnType<typeof setTimeout>;
    const poll=async()=>{
      try {const latest=await api<Board>(day,'/board','GET',undefined,accountHeaders(clefPair));if(!stopped){setBoard(latest);setError('');}}
      catch {if(!stopped)setError('진행 상황을 불러오지 못했어요. 다시 연결하고 있습니다.');}
      if(!stopped) timer=setTimeout(poll,500);
    };
    timer=setTimeout(poll,250);
    return ()=>{stopped=true;clearTimeout(timer);};
  },[day,batch?.id,processing,clefPair]);
  const received=batch?.ids.length??0;
  useEffect(()=>{
    if(!batch || batch.id!==liveRun || !wall.current) return;
    const reduce=window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let index=0;
    for(const tile of wall.current.querySelectorAll<HTMLButtonElement>('.tile[data-id]')){
      const id=tile.dataset.id!;
      if(animated.current.has(id)) continue;
      animated.current.add(id);
      if(!reduce) tile.animate([{opacity:0,transform:'translateY(4px)'},{opacity:1,transform:'translateY(0)'}],
        {duration:160,delay:Math.min(index++,49)*8,fill:'backwards'});
    }
  },[liveRun,batch?.id,received]);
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
    if (audience.trim()!==board?.audience) setBoard(await api<Board>(day,'/audience','PUT',{audience},accountHeaders(clefPair)));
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
  const arrivalOrder = new Map(batch?.ids.map((id,i)=>[id,i]));
  const showArrivalOrder = !history && batch?.id===liveRun;
  // Same rule as the server: fit group first, then views with a capped nudge from this account's picks.
  const fitRank=(r:Row)=>({high:0,medium:1,low:2}[classification(r,scopeAudience)?.fit??'']??3);
  const byFit=(nudge:boolean)=>(a:Row,b:Row)=>{
    const score=(r:Row)=>Math.log10((r.source?.views??0)+1)+(nudge?board?.affinity?.[r.id]??0:0);
    return fitRank(a)-fitRank(b) || score(b)-score(a) || (b.source?.views??0)-(a.source?.views??0);
  };
  const plainOrder=new Map([...scoped].sort(byFit(false)).map((r,i)=>[r.id,i]));
  const nudgedOrder=new Map([...scoped].sort(byFit(true)).map((r,i)=>[r.id,i]));
  const ranked=scoped.filter(r=>filter==='all' || (classification(r,scopeAudience)?.fit??'pending')===filter)
    .sort((a,b)=>showArrivalOrder?(arrivalOrder.get(a.id)??0)-(arrivalOrder.get(b.id)??0):byFit(true)(a,b));
  async function start() {
    setFilter('all');setHistory(false);setFocused('');
    const result=await api<Board>(day,'/runs','POST',{query,audience},clefHeaders());
    animated.current.clear();
    setLiveRun(result.run?.id??'');
    setFocused(result.run?.ids[0]??'');
    setBoard(result);setSettings(false);
  }
  const active=ranked.find(r=>r.id===focused)??ranked.find(r=>r.id===picked?.id)??ranked[0];
  function inspect(id:string, resetFilter=false) {
    if(resetFilter) setFilter('all');
    setFocused(id);
    if(window.matchMedia('(max-width: 760px)').matches) inspector.current?.scrollIntoView({block:'start'});
  }
  const measured=scoped.filter(r=>r.source?.views!=null);
  const views=active?.source?.views;
  const viewRank=views==null?null:{position:1+measured.filter(r=>r.source!.views!>views).length,total:measured.length};
  const n=lastRows.length;
  const latestCounts=lastRows.reduce((acc,row)=>{
    const t=classification(row,scopeAudience);
    if(t) acc[t.fit]=(acc[t.fit]??0)+1;
    return acc;
  },{} as Record<string,number>);
  const elapsed=batch?.finished_at?(Date.parse(batch.finished_at)-Date.parse(batch.started_at))/1000:null;
  const channelCount=new Set(lastRows.map(r=>r.source?.credit).filter(Boolean)).size;
  const metrics=[['수집 영상',number(n),'편'],['분류 완료',number(done),'편'],['참고 채널',number(channelCount),'개'],
    ['우선 검토',number(latestCounts.high??0),'편'],['각도 수정',number(latestCounts.medium??0),'편'],['분류 시작→종료',elapsed!=null && elapsed>=0?elapsed.toFixed(1):'—',elapsed!=null?'초':'']];
  const decisions=Object.keys(actions).map(key=>[actions[key],scoped.filter(r=>r.decision===key).length] as const);
  const pendingDecision=scoped.filter(r=>!r.decision).length;
  const bands=[['10만 이상',100000,Infinity],['1만~10만 미만',10000,100000],['1만 미만',0,10000]] as const;
  const needsReview=scoped.filter(r=>r.decision!=='pick' && r.decision!=='hold' &&
    (!classification(r,scopeAudience) || classification(r,scopeAudience)?.fit==='medium' || r.decision==='revise'));
  return <main className="studio-app today">
    <header className="desk-head"><div><h1>오늘 만들 영상 고르기</h1><p>{batch ? <><b>{batch.query}</b><span> / </span>{batch.audience}<span> / </span>최근 90일</> : '주제와 시청자를 정하고 YouTube 영상을 비교하세요.'}</p></div>
    <nav><a href="/">제작 스튜디오 ↗</a><input aria-label="선택 날짜" type="date" value={day} onChange={e=>{if(e.target.value)location.href='?mode=today&day='+e.target.value;}}/>
      <button aria-expanded={settings} onClick={()=>setSettings(!settings)}>{settings?'닫기':'검색·설정'}</button></nav></header>
    {(settings || (board && !batch && !rows.length)) && <section className="desk-tools">
    <form className="today-search" onSubmit={e=>{e.preventDefault();void run('YouTube에서 첫 영상 묶음을 가져오는 중…',start);}}>
      <label>찾을 주제<input value={query} maxLength={180} required onChange={e=>setQuery(e.target.value)} placeholder="예: 작은 집 책상 정리"/></label>
      <label>대상 시청자<input value={audience} maxLength={180} required onChange={e=>setAudience(e.target.value)} placeholder="예: 좁은 책상에서 재택근무하는 사람"/></label>
      <div className="today-submit"><button className="today-primary" disabled={!board || !!busy || processing || !query.trim() || !audience.trim()}><Search size={16}/>영상 최대 100편 찾아 분류</button>
      <small>최근 90일 · 조회수 순 수집 · Clef가 제목과 공개 설명으로 시청자 적합도를 분류합니다.</small></div></form>
      <details><summary>내 아이디어 직접 추가</summary><form className="today-inputrow" onSubmit={e=>{e.preventDefault();void run('후보 저장 중',async()=>{
        const key='own-'+crypto.randomUUID().replaceAll('-','');merge(await api<Row>(day,'/draft/'+key,'PUT',{title:manual}));setManual('');setFilter('all');setHistory(true);setFocused(key);setSettings(false);
      });}}><input aria-label="새 후보 제목" maxLength={180} value={manual} onChange={e=>setManual(e.target.value)} placeholder="내가 만들 영상의 제목"/><button disabled={!board || !!busy || !manual.trim()}>추가</button></form></details>
      <details><summary>Clef 연결</summary><label>Cloudflare 계정 ID<input value={account} autoComplete="off" onChange={e=>setAccount(e.target.value)}/></label>
        <label>Workers AI API 토큰<input type="password" autoComplete="off" value={token} onChange={e=>setToken(e.target.value)}/></label><small>서버에 연결 설정이 있으면 비워 둬도 분류·검토는 돼요. ‘제작’으로 고른 영상을 다음 날부터 추천 순서에 반영하려면 계정 ID와 토큰을 모두 입력하고, 새로 분류나 검토를 한 번 마친 뒤 ‘제작’을 골라 주세요. 그 전에 고른 영상은 반영되지 않아요. 입력한 값은 이 탭에서만 쓰고 저장하지 않아요.</small></details>
    </section>}
    <div className="kpis" aria-label="최근 검색 지표">{metrics.map(([label,value,unit])=><div key={label} title={label==='참고 채널'?'서로 다른 채널 표시 이름 수':label==='분류 시작→종료'?'저장된 시작 시각과 종료 시각의 차이':undefined}><small>{label}</small><strong>{board?value:'—'}<em>{unit}</em></strong></div>)}</div>
    {(busy || captionWork || message || error || processing || (batch && (missing>0 || batch.next_page)) || picked) && <div className="desk-status">
      {picked && <a href={'/?project='+picked.project}><Check size={13}/> 오늘의 선택 · {picked.title} <ArrowRight size={13}/></a>}
      <span role="status">{busy || (captionWork?'자막 확인 중…':processing?(batch.next_page?'수집 중 · '+n+'편 도착':'수집 완료 · '+n+'편')+' · '+done+'편 분류 완료':message)}</span>
      {batch?.collection_error && <span role="alert">수집 중단 · {n}편 저장됨. {batch.collection_error}</span>}
      {!!failed && <span>{failed}편 실패</span>}{batch?.state==='interrupted' && <span>분류 중단</span>}
      {batch && !processing && (missing>0 || batch.next_page) && <button disabled={!!busy} onClick={()=>void run('미분류 후보 재시도 중',async()=>{
          setBoard(await api<Board>(day,'/runs/'+batch.id+'/resume','POST',undefined,clefHeaders()));
      })}>{batch.next_page?'수집·분류 이어가기':'남은 '+missing+'편 분류하기'}</button>}
      {error && <span role="alert">{error}</span>}</div>}
    <div className="workbench">
      <section className="desk-panel mosaic-panel" ref={wall}><div className="panel-heading"><h2>참고 영상</h2><b>{ranked.length} / {scoped.length}편</b></div>
        <div className="wall-tools"><select aria-label="참고 영상 필터" value={filter} onChange={e=>setFilter(e.target.value)}>
          <option value="all">적합도 전체</option>{Object.entries(fits).map(([k,v])=><option key={k} value={k}>{v} {counts[k]}</option>)}<option value="pending">미분류 {counts.pending}</option></select>
          {batch && rows.length>lastRows.length && <button onClick={()=>{setHistory(!history);setFilter('all');}}>{history?'이번 검색만 보기':'이 날짜의 전체 후보'}</button>}
          <small>썸네일을 눌러 판정 확인</small></div>
        <div className="mosaic">{ranked.map(row=><button key={row.id} data-id={row.id} title={row.title} aria-label={row.title} aria-pressed={row.id===active?.id}
          className={'tile '+(row.id===active?.id?'is-focused':'')} onClick={()=>inspect(row.id)}><Thumb row={row}/>
          {row.decision==='pick' && <i aria-label="오늘의 선택">✓</i>}</button>)}</div>
        {!ranked.length && <p className="empty">{!board?'불러오는 중…':filter!=='all'?'이 그룹에 해당하는 영상이 없습니다.':batch?'검색 결과가 없습니다.':'첫 검색을 시작하세요.'}</p>}
      </section>
      <div className="desk-right"><section className="desk-panel inspector" ref={inspector}><div className="panel-heading"><h2>선택한 영상 분석</h2>
        <span>{active?String(ranked.findIndex(r=>r.id===active.id)+1).padStart(2,'0')+' / '+ranked.length:'—'}</span></div>
        {active?<Candidate key={active.id} row={active} viewRank={viewRank} nudged={(nudgedOrder.get(active.id)??0)<(plainOrder.get(active.id)??0)} audience={scopeAudience} picked={active.id===board?.selected} busy={!!busy || processing}
          edit={edits[active.id]??{title:active.title,script:active.script}} onEdit={next=>setEdits(e=>({...e,[active.id]:next}))}
          onCaption={()=>void captions([active])} onReview={()=>void run('Clef 검토 중',()=>review([active]))}
          onSave={(title,script)=>void run('수정 저장 중',async()=>merge(await api<Row>(day,'/draft/'+active.id,'PUT',{title,script})))}
          onDecision={d=>void run('선택 저장 중',async()=>{if(!board?.run && audience.trim()!==board?.audience && audience.trim())await saveAudience();
            setBoard(await api<Board>(day,'/decision/'+active.id+'/'+d,'PUT',undefined,accountHeaders(clefPair)));})}/>:<p className="empty">영상이 있으면 분석 내용을 이곳에 표시합니다.</p>}
          <button className="back-wall" onClick={()=>wall.current?.scrollIntoView({block:'start'})}><ArrowLeft size={13}/> 영상 모아보기</button>
      </section>
      <section className="desk-panel"><div className="panel-heading"><h2>후보 분포</h2><span>{scoped.length}편 기준</span></div>
        <div className="distributions"><div><h3>시청자 적합도</h3>{Object.entries(fits).map(([k,v])=><div key={k} title={criteria[k]}><Meter label={v} value={counts[k]} total={scoped.length} tone={k} active={filter===k} onClick={()=>setFilter(filter===k?'all':k)}/></div>)}
          {counts.pending>0 && <Meter label="미분류" value={counts.pending} total={scoped.length} active={filter==='pending'} onClick={()=>setFilter(filter==='pending'?'all':'pending')}/>}</div>
          <div><h3>영상 조회수</h3>{bands.map(([label,min,max])=><Meter key={label} label={label} value={scoped.filter(r=>r.source?.views!=null && r.source.views>=min && r.source.views<max).length} total={scoped.length}/>)}
          {scoped.some(r=>r.source?.views==null) && <Meter label="미확인" value={scoped.filter(r=>r.source?.views==null).length} total={scoped.length}/>}</div>
          <div><h3>내 결정</h3>{decisions.map(([label,value])=><Meter key={label} label={label} value={value} total={scoped.length}/>)}<Meter label="미결정" value={pendingDecision} total={scoped.length}/></div></div>
      </section>
      <section className="desk-panel review-queue"><div className="panel-heading"><h2>한 번 더 볼 후보</h2><span>{needsReview.length}편</span></div>
      {needsReview.length?<div className="queue-strip">{needsReview.map(row=><button key={row.id} onClick={()=>inspect(row.id,true)} title={row.title}>
        <small>{fits[classification(row,scopeAudience)?.fit??'']??'미분류'}</small><strong>{row.title}</strong></button>)}</div>:<p className="empty">다시 검토할 후보가 없습니다.</p>}</section></div></div></main>;
}
