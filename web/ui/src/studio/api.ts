export type Asset = {
  id: string; name: string; kind: 'image' | 'video' | 'audio'; url: string;
  source: 'upload' | 'ai' | 'reference'; duration?: number;
  reference_id?: string; credit?: string; source_url?: string; license?: string; prompt?: string;
};
export type Reference = {
  id: string; title: string; kind: 'image' | 'video'; url: string; thumbnail: string;
  source_url: string; provider: string; credit: string; license: string; reason: string; importable: boolean;
};
export type Suggestions = {
  keywords: {text: string; angle: string; reason: string; evidence: string}[];
  hooks: {text: string; type: string; keyword: string; reason: string}[];
  search_queries: string[]; image_prompts: string[]; caption: string; source: string; notices: string[];
};
export type KeywordResearch = {
  provider: string; seeds: string[]; queried_at: string; total_found: number; notices: string[];
  items: {keyword: string; is_seed: boolean; pc: string; mobile: string; monthly_total: number | null; monthly_label: string; competition: string}[];
};
export type Scene = {id: string; text: string; asset_id: string; duration: number; trim_start: number};
export type TemplateBackground = {kind:"solid"|"photo"|"illustration";color:string;description:string};
export type TextRegion = {mood?:Mood|null;role:'title'|'body'|'label'|'cta'; text:string; x:number;y:number;width:number;size:number;rotation:number;color:string;outline:string|null;align:'left'|'center'|'right';bold:boolean};
export type Vision = {source?:'gemini'|'manual';name:string;composition:string;palette:string[];wash:string;strength:number;regions:TextRegion[]};
export type Mood = 'clean'|'impact'|'friendly'|'handwritten'|'serious'|'elegant'|'breezy'|'kitsch'|'speedy'|'sturdy';
export type Design = {background?:TemplateBackground|null;source_size?:[number,number]|null; mood?:Mood|null;vision?: Vision|null; key:string; name:string; align:"left"|"center"|"right"; wash:string; ink:string; strength:number; title_y:number; body_y:number};
export type ArchivePage = {images:{key:string;url:string}[];cursor:string|null};
export type Project = {
  design?: Design | null;
  id: string; title: string; script: string; topic: string; audience: string; goal: string; language: string;
  keywords: string[]; hook: string; caption: string; cta: string;
  style: 'photo' | 'shade' | 'editorial'; font: 'pretendard' | 'blackhansans' | 'dohyeon' | 'chosun' | 'grace' | 'bombaram' | 'gamdasal' | 'jilju' | 'tenada';
  position: 'top' | 'center' | 'bottom'; scenes: Scene[]; audio_asset_id: string | null;
  assets: Asset[]; references: Reference[]; created_at: string; updated_at: string;
  keyword_research?: KeywordResearch; suggestions?: Suggestions; last_render?: RenderJob | null;
};
export type Capabilities = {ai_text: boolean; ai_images: boolean; ai_narration: boolean; reference_search: boolean; keyword_search: boolean; youtube_search: boolean};
export type RenderJob = {
  id: string; status: 'queued' | 'running' | 'done' | 'error'; progress: number; stage: string; error?: string;
  outputs?: {video: string; cover: string; subtitles: string; project: string};
};

export type LocalJob = {id:string;status:'queued'|'running'|'done'|'failed';sources?:{id:string;name:string;source_url:string;license?:string;credit?:string}[];needs_media?:boolean;video?:string;voice?:string;
  result?:{title:string;shots:{text:string;duration:number;asset_id:string}[]}};
export function emptyProject(): Project {
  return {id: '', title: '', script: '', topic: '', audience: '', goal: '', language: 'ko', keywords: [], hook: '',
    caption: '', cta: '', style: 'photo', font: 'pretendard', position: 'top', scenes: [], audio_asset_id: null,
    assets: [], references: [], created_at: '', updated_at: ''};
}

export function editableProject(project: Project) {
  // Assets and timestamps belong to the server. A draft can never replace an upload.
  const {title, script, topic, audience, goal, language, keywords, hook, caption, cta, design, style, font, position, scenes, audio_asset_id, references} = project;
  return {title, script, topic, audience, goal, language, keywords, hook, caption, cta, design, style, font, position, scenes, audio_asset_id, references};
}

let browserApiKey = '';
export function setBrowserApiKey(value: string) { browserApiKey = value; }
function aiJson(body: unknown): RequestInit {
  const options = json('POST', body);
  if (browserApiKey) options.headers = {...options.headers, 'X-OpenAI-API-Key': browserApiKey};
  return options;
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`/api/studio${path}`, options);
  if (!response.ok) {
    let detail = `요청을 처리하지 못했어요 (${response.status}). 다시 시도해 주세요.`;
    try {
      const data = await response.json();
      if (typeof data.detail === 'string') detail = data.detail;
      else if (Array.isArray(data.detail)) detail = data.detail.map((item: {msg?: string}) => item.msg).filter(Boolean).join(' · ') || detail;
    } catch { /* Keep the useful HTTP status for non-JSON server errors. */ }
    throw new Error(detail);
  }
  return response.json() as Promise<T>;
}

function json(method: string, body: unknown): RequestInit {
  return {method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)};
}
const projectPath = (id: string) => `/projects/${encodeURIComponent(id)}`;

export const studioApi = {
  localStatus: () => request<{enabled:boolean;connected:boolean}>('/local-production/status'),
  localStart: (id:string,direction:string,commons_query:string,auto_commons:boolean) => request<LocalJob>(projectPath(id)+'/local-jobs',json('POST',{direction,commons_query,auto_commons})),
  localLatest: (id:string) => request<{enabled:boolean;job:LocalJob|null}>(projectPath(id)+'/local-jobs'),
  archive: (cursor: string) => request<ArchivePage>('/archive/images?cursor='+encodeURIComponent(cursor)),
  vision: (key:string,mode:'fast'|'precision',geminiKey:string) => {
    const options = json('POST',{key,mode});
    if(geminiKey) options.headers = {...options.headers,'X-Gemini-API-Key':geminiKey};
    return request<{design:Design;cached:boolean;model:string}>('/archive/design/vision',options);
  },
  analyze: (key: string) => request<Design>('/archive/design', json('POST', {key})),
  resolveTemplate: (design: Design) => request<Design>('/templates/resolve',json('POST',design)),
  templates: () => request<Design[]>('/templates'),
  saveTemplate: (design: Design) => request<Design>('/templates', json('POST', design)),
  capabilities: () => request<Capabilities>('/capabilities'),
  list: () => request<{projects: Project[]}>('/projects'),
  create: (title: string) => request<Project>('/projects', json('POST', {title})),
  get: (id: string) => request<Project>(projectPath(id)),
  save: (project: Project) => request<Project>(projectPath(project.id), json('PUT', editableProject(project))),
  upload: (id: string, files: File[], referenceId?: string) => {
    const body = new FormData();
    files.forEach((file) => body.append('files', file));
    return request<{assets: Asset[]}>(`${projectPath(id)}/assets${referenceId ? `?reference_id=${encodeURIComponent(referenceId)}` : ''}`, {method: 'POST', body});
  },
  keywords: (id: string, query: string) => request<KeywordResearch>(`${projectPath(id)}/keywords/search`, json('POST', {query})),
  suggest: (id: string) => request<Suggestions>(`${projectPath(id)}/suggestions`, aiJson({})),
  images: (id: string, prompt: string, count: number) => request<{assets: Asset[]; errors: string[]}>(`${projectPath(id)}/images`, aiJson({prompt, count})),
  narration: (id: string, voice: string) => request<{assets: Asset[]}>(`${projectPath(id)}/narration`, aiJson({voice})),
  references: (id: string, query: string, kind: 'all' | 'image' | 'video', provider: 'all' | 'commons' | 'youtube' = 'all') => request<{items: Reference[]; notices: string[]}>(`${projectPath(id)}/references/search`, json('POST', {query, kind, provider})),
  importReference: (id: string, reference: Reference) => request<{assets: Asset[]}>(`${projectPath(id)}/references/import`, json('POST', reference)),
  render: (id: string) => request<RenderJob>(`${projectPath(id)}/render`, json('POST', {})),
  renderStatus: (id: string, renderId: string) => request<RenderJob>(`${projectPath(id)}/renders/${encodeURIComponent(renderId)}`),
  renderProject: (id: string, renderId: string) => request<Project>(`${projectPath(id)}/renders/${encodeURIComponent(renderId)}/project.json`),
};

export function referenceAsset(assets: Asset[], reference: Reference) {
  return assets.find((asset) => asset.kind === reference.kind && (asset.reference_id === reference.id || (!!reference.source_url && asset.source_url === reference.source_url)));
}

export const moodFonts = {clean:'Studio Pretendard', impact:'Studio Black Han', friendly:'Studio Jua', handwritten:'Studio Nanum Pen',serious:'Studio Chosun',elegant:'Studio Grace',breezy:'Studio Bombaram',kitsch:'Studio Gamdasal',speedy:'Studio Jilju',sturdy:'Studio Tenada'};

export const moodLabels = {clean:'담백한 · 프리텐다드',impact:'강렬한 · 검은고딕',friendly:'친근한 · 주아',handwritten:'손글씨 · 나눔손글씨펜',serious:'진지한 · 조선일보명조',elegant:'우아한 · 우아한세리프 (영문 없음)',breezy:'산뜻한 · HS봄바람체',kitsch:'키치한 · 감다살체',speedy:'속도감 있는 · 질주체',sturdy:'묵직한 · 태나다체'};
