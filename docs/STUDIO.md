# Reel Room 통합 스튜디오 — 구현 계약 (2026-11-13)

사람이 쓴 대본을 보존하며 키워드·후킹·참고 자료·여러 AI 이미지 중 사용자가 선택해 세로 릴스를 만든다. Instagram Maker의 Photo Hook / Soft Shade / Editorial 타이틀 합성은 같은 프로젝트의 스타일이 된다. 기존 Reel Room 자동 컷 편집은 `?mode=cut`로 유지한다. 기본 진입은 새 스튜디오다.

## 구현 결정

기존 React/Vite + FastAPI + Pillow/ffmpeg를 재사용한다. 별도 Sites 앱이나 중복 편집 엔진을 만들지 않는다. 사용자 요청이 구현 승인 범위다. warm white/lemon, Pretendard, 단계형 텍스트 내비게이션으로 대본부터 시작한다. 첨부 사진의 UI는 사용하지 않는다. 최종 결과는 1080×1920 MP4, 커버 JPG, SRT, 프로젝트 JSON이다. 사용자 확정: 직접 녹음 업로드 + 대본 자막과 AI 내레이션을 모두 지원한다. 내레이션이 장면보다 길면 렌더를 막고 장면 길이를 조절한다. 자막 타이밍은 장면 길이로 편집하며 자동 음성 인식 정렬은 포함하지 않는다. 선택한 음성만 사용하고 원본 영상의 소리는 제외한다.

## API 계약

모든 API는 `/api/studio` 아래. 오류는 `{detail:string}`. JSON 저장은 원자적이며 로컬 데이터는 Git 제외. base 디렉터리는 `VIDAUTO_STUDIO_DIR`, 기본 `web/studio-data`다. 기존 영상 처리 세마포어를 공유한다.

- `GET /capabilities` → `{ai_text:boolean,ai_images:boolean,reference_search:boolean,ai_narration:boolean,keyword_search:boolean,youtube_search:boolean}`.
- `GET /projects` → `{projects:Project[]}` (최신순).
- `POST /projects` body `{title?:string}` → Project.
- `GET /projects/{id}` → Project.
- `PUT /projects/{id}` body Project editable fields → Project. 서버 소유 assets/id/timestamps는 덮어쓰지 않는다.
- `POST /projects/{id}/assets?reference_id=<saved-reference-id>`는 참고 자료에 파일 1개를 연결한다. 실제 파일 종류를 확인하고 자산의 서버 소유 `reference_id`/`source_url`에 저장한다. 영상은 1초 이상이며 잘못된 종류는 파일과 메타데이터를 롤백한다. 기존 `/assets` 다중 첨부는 유지한다.
- `POST /projects/{id}/assets` multipart `files` (여러 image/video/audio) → `{assets:Asset[]}` 새 자산만. 업로드는 200MB/파일, 500MB/요청, 프로젝트 100개 제한. ffprobe/PIL 검증.
- `GET /projects/{id}/assets/{asset_id}` → 미디어 inline.
- `POST /projects/{id}/keywords/search` body `{query:string}` → `{provider,seeds,queried_at,total_found,items,notices}`. 쉼표/줄바꿈으로 1~5개, 중복 제거·공백 정규화, 입력어 우선 및 검색량순 최대 45개. 서버 소유 `keyword_research`에 저장하고 PUT으로 위조/삭제하지 않음. 항목 `{keyword,is_seed,pc,mobile,monthly_total:number|null,monthly_label,competition}`. 비공개/누락 수치는 범위/미확인으로 보존.
- `POST /projects/{id}/suggestions` body `{}` → Suggestions. 저장한 script/topic/audience/goal/language 사용. 원문 변형 금지.
- `POST /projects/{id}/images` body `{prompt:string,count:2|3|4|5|6}` → `{assets:Asset[],errors:string[]}`. 후보는 저장, 선택은 사용자. 서버 모델 설정, 비밀은 서버에만.
- `POST /projects/{id}/narration` body `{voice:"alloy"|"nova"|"onyx"|"shimmer"|"echo"|"fable"}` → `{assets:Asset[]}`. 원문 그대로 읽는 AI 음성, 4000자 제한.
- `POST /projects/{id}/references/search` body `{query:string,kind:'all'|'image'|'video',provider?:'all'|'commons'|'youtube'}` → `{items:Reference[],notices:string[]}`. 실제 제공자의 검색 결과만 출력, 생성된 링크 금지.
- `POST /projects/{id}/references/import` body Reference → `{assets:Asset[]}`. 허용 공급자 미디어만 제한 다운로드. YouTube는 참고 링크만 저장하고 직접 다운로드하지 않음.
- `POST /projects/{id}/render` body `{}` → RenderJob.
- `GET /projects/{id}/renders/{render_id}` → RenderJob.
- `GET /projects/{id}/renders/{render_id}/{filename}` → 파일. 출력 경로는 서버 결정.

```ts
type Asset = {id:string;name:string;kind:'image'|'video'|'audio';url:string;source:'upload'|'ai'|'reference';credit?:string;source_url?:string;license?:string;prompt?:string};
type Reference = {id:string;title:string;kind:'image'|'video';url:string;thumbnail:string;source_url:string;provider:string;credit:string;license:string;reason:string;importable:boolean};
type Suggestions = {keywords:{text:string;angle:string;reason:string;evidence:string}[];hooks:{text:string;type:string;keyword:string;reason:string}[];search_queries:string[];image_prompts:string[];caption:string;source:string;notices:string[]};
type Scene = {id:string;text:string;asset_id:string;duration:number;trim_start:number};
type Project = {id:string;title:string;script:string;topic:string;audience:string;goal:string;language:string;keywords:string[];hook:string;caption:string;cta:string;style:'photo'|'shade'|'editorial';font:'pretendard'|'blackhansans'|'dohyeon'|'chosun'|'grace'|'bombaram'|'gamdasal'|'jilju'|'tenada';position:'top'|'center'|'bottom';scenes:Scene[];audio_asset_id:string|null;assets:Asset[];references:Reference[];created_at:string;updated_at:string;suggestions?:Suggestions;last_render?:RenderJob|null};
type RenderJob = {id:string;status:'queued'|'running'|'done'|'error';progress:number;stage:string;error?:string;outputs?:{video:string;cover:string;subtitles:string;project:string}};
```

## Provider 모듈 계약 (`web/studio_ai.py`)

- `capabilities() -> dict`
- `suggest(project:dict) -> dict` Suggestions. OpenAI 기존 SDK 사용. API 미설정 시 명확한 ValueError, 가짜 AI 결과 금지. 최소 10 키워드/5각도, 5개 서로 다른 후킹 유형. title-and-naming/inflow·tone 준수, 검색량 미확인, 숫자/경험 날조 금지.
- `generate_images(project:dict,prompt:str,count:int,output_dir:Path) -> dict` `{images:[{path:str,name:str,prompt:str}],errors:[str]}`. 기존 SDK의 b64 이미지로 각각 별도 PNG 저장, 실제 API 호출만. 참조 업로드 이미지는 향후 선택적 편집 입력; 기본 생성은 대본/선택 키워드/프롬프트 기준.
- `search_references(project:dict,query:str,kind:str) -> dict` `{items:Reference[],notices:[]}`. Commons 무료 검색 + 가능한 기존 provider. AI 검색어는 suggest의 search_queries 제공. 유효 출처·권리정보·이미지/영상 추천.
- `generate_narration(project:dict,voice:str,output_dir:Path) -> dict` `{path:str,name:str,kind:"audio"}`. 사용자 대본 원문을 읽고 저장한다.
- `import_reference(reference:dict,output_dir:Path) -> dict` `{path:str,name:str,kind:str}`. allowlist, redirect 검증, 사이즈·타임아웃, 미디어 검증은 호출자가 추가 실행.

## 작업 계획과 검증

1. **프로젝트/합성 (root)**: 저장·업로드·유효성·원문 보존 테스트를 먼저 실패 확인. JSON 저장과 라우터, Pillow 타이틀/자막과 ffmpeg 합성 구현. 실제 이미지+클립으로 MP4/SRT/JPG 검증. 사용자 변경이 있는 remotion-map 파일은 만지지 않음.
2. **UI (Developer)**: src/studio/ 전용 파일과 App.tsx만 소유. 저장/재열기, 대본·추천·소재·조합·출력, 후보 선택/재생성/변경, 반응형. 서버 호출은 studio/api.ts로 모음. 타입 체크·Vite build.
3. **AI/추천 (Operator)**: studio_ai.py와 해당 테스트만 소유. provider JSON 검증·누락키·실패·부분생성·검색 실패·불허 URL 검증. 외부 API 계약은 공식 자료 확인. 유료 API 실제 실행은 하지 않음.
4. **Planner/Marketer 검토**: 대본 보존, 후보 각도·후킹 기준, 선택·조합 결과 연결을 독립 확인. 리뷰는 구현 범위를 늘리지 않음.
5. **통합**: pytest, build, 실제 브라우저 375/768/1440px, 업로드→선택→MP4→재열기. README·운영 중앙 문서 갱신. 의도 파일만 기본 브랜치 commit/push, SHA 확인. 운영 배포는 별도 경계로 남김.

## 검토 초점

동시 저장과 업로드의 자산 손실, 긴 한글/줄바꿈 자막, 손상 파일·경로 탈출·외부 URL, AI 부분실패/중복 클릭, 재시작과 기존 프로젝트 복구. 원본 대본·사용자가 선택한 후킹은 추천 호출이 덮어쓰지 않는다. 실제 검색 데이터를 받지 않았다면 검색량/인기도를 만들지 않는다.

## 진행 증거

- Context Pack: product route `/tmp/reel-studio-context.json` (2026-11-13). content route는 삭제된 `insights/title-selection-pressure.mdx`를 가리켜 실패했으며, product 필수 문서와 실제 title-and-naming 정본을 사용했다.
- Planner/Developer/Marketer/Operator 검토를 수행했다. Planner 지적에 따라 음성 길이 검증, 원문/선택값 보존, 추천과 마지막 출력의 서버 복구를 추가했다.
- 초기 구현 이후 사용자 승인을 받아 운영에 반영했다. 코드 push는 이미지 빌드이며 운영 반영은 별도로 Space manifest를 게시·적용·검증한다. 현재 배포 기록은 Space `apps/reel-room/README.md`를 따른다.
- 최종 Python 테스트: 186 passed, 49 warnings. UI TypeScript/Vite 빌드와 대상 oxlint, diff 검증 통과. 업로드 일괄 실패 복구, 영상 스트림 길이, 추천의 미확인 수치, 이모지 경계, 참고 자료 50개 한도에서 저장 유지도 검증했다.
- 실제 브라우저: 직접 작성 대본 → 이미지 2개 → 녹음 6초 → 장면 2개 → 실제 1080×1920 H.264/AAC MP4 → 저장/재열기. 375/768/1440px에서 가로 넘침·페이지 오류 없음. 테스트 소재·음성은 합성 fixture이며 실제 사용자 또는 AI 생성물로 표시하지 않았다.
- 실제 무료 Commons 검색으로 이미지·영상 결과 10개를 확인했다. 유료 이미지·추천·AI 내레이션은 공급자 모의 응답으로 검증했으며 실제 호출·품질 검증은 아직 하지 않았다. 실행 증거 정본은 Infinity `reel-room-studio-20261113`이다.

## 운영 검증에서 확인한 수정 (2026-11-13)

운영 계정의 모델 목록과 [OpenAI Image API](https://developers.openai.com/api/reference/resources/images/methods/generate)를 대조해 기존 기본값 gpt-image-1이 2026-10-23 종료된 것을 확인했다. 기본값을 지원 중인 gpt-image-1.5로 수정했다. 1024×1536·low·복수 후보 계약은 동일하다. 기본 모델 회귀 검증 RED→GREEN을 확인한다. 운영 manifest에도 VIDAUTO_STUDIO_IMAGE_MODEL을 명시해 배포 이미지의 기본값에 의존하지 않는다.

운영 Secret의 인증과 모델 목록 조회는 통과했지만 텍스트·이미지·음성 생성은 상류 429로 실패했다. 이 계정 한도/빈도 문제는 모델 기본값 수정과 구분하며 성공으로 기록하지 않는다.

첫 운영 이미지의 무료 참고 검색 검증에서 `ModuleNotFoundError: httpx`를 확인했다. 로컬에는 httpx 0.28.1/OpenAI 2.44.0이 있었지만 최신 OpenAI 3.50.0은 httpx를 자동 설치하지 않았다. 직접 의존성을 requirements-web.txt에 명시하고 OpenAI SDK를 검증한 2.44.0으로 고정했다. Docker 빌드에서 Studio 세 모듈을 실제 import해 의존성 누락이 운영까지 넘어가지 않도록 했다. 이후 유료 검증은 사용자 요청으로 보류하며 무료 검색·수동 제작·영구 저장을 계속 검증한다.

## 2026-11-13 후속: 검색 API와 브라우저 입력 키

사용자는 AI 없이 title-and-naming 스킬 API 직접 조회, 쉽게 찾는 참고영상/이미지, 화면의 AI 키 입력을 요청했다. Naver SearchAd는 `web/studio_keywords.py`의 독립 모듈·세마포어·capability로 실행하고 LLM 대체값을 만들지 않는다. YouTube는 기존 GOG_YOUTUBE_API_KEY를 별칭으로 지원하며 출처 선택 시 해당 API만 호출한다. 검색 chips·이미지/영상 분리·출처 필터·모달 미리보기·원본/외부 검색·보관/가져오기를 제공한다. YouTube 임베드는 업로더나 브라우저 정책에 따라 재생이 제한될 수 있어 원본 링크를 함께 제공한다.

AI POST 3종(suggestions/images/narration)은 선택적 `X-OpenAI-API-Key` 헤더를 받는다. 현재 탭 메모리에서만 유지하고 요청마다 SDK에 직접 전달한다. 서버 환경·프로젝트 파일을 수정하지 않으며 다른 사용자/요청으로 전달하지 않는다. 브라우저 키가 없으면 서버 키를 사용한다. 서버와 브라우저 모두 키 형식을 검증하되 실제 인증/한도 확인은 생성 요청에서 수행한다. 키가 있는 capability는 연결 가능 여부이며 생성 성공 보장이 아니다. 생성 API 실호출 검증은 사용자 지시로 계속 보류한다.

검증: 전체 Python 212개 통과(기존 경고 49개), 실제 Naver SearchAd(세계여행/신혼여행 후보 872개 중 45개), YouTube 한국어 검색 6개, Commons 이미지 8개 반환. 375/768/1440px 브라우저에서 첫 검색어·선택 저장/복원, 브라우저 키의 AI 요청 헤더 한정 전달·저장소 미보관·새로고침 삭제를 확인했다. AI 키 전달은 모의 SDK/브라우저 가로채기로 검증했고 유료 호출은 0회다. 배포 결과는 Space와 KL 운영 문서를 따른다.

## 참고 링크의 장면 소재 연결

YouTube를 보관해도 4번에서 선택할 수 없다는 사용자 피드백에 따라, 3·4번에 보관한 참고 자료와 파일 연결 상태를 표시한다. 4번의 소재 선택에는 미연결 참고 자료도 표시하되 선택하면 파일 연결을 요청한다. 업로드한 실제 파일만 asset_id로 지정하며 같은 장면의 대본/자막을 유지하고 원본 길이를 넘지 않도록 duration/trim을 조정한다. 연결 메타데이터는 서버 자산 소유이므로 오래된 PUT도 연결을 지우지 않는다.

직접 YouTube 가져오기는 메타데이터 조회 시 로그인/봇 확인으로 거부됐으며, 이를 우회하지 않았다. 영상 원본 파일 연결을 지원하며 YouTube 링크 자체를 출력 가능한 자산으로 표시하지 않는다. 시험용 yt-dlp는 제품 의존성에 포함하지 않는다.

## 오늘 만들 영상 고르기

주제와 대상 시청자를 입력해 **영상 최대 100편 찾아 분류**를 한 번 누릅니다. 최근 90일 YouTube 검색 결과를 조회수 순으로 50개씩 조회해 고유 영상 100개 또는 마지막 페이지까지 수집합니다. 영상 ID 중복을 제거하고 공개 설명·조회수·게시일을 일괄 조회합니다. 화면에 실제 수집 수, 완료·처리 중·대기·실패 수, 종료 시각을 표시합니다. 이전 날짜와 이전 후보·선택은 유지합니다.

**우선 검토**는 시청자에게 볼 이유가 뚜렷한 후보, **각도 수정**은 관심사가 겹치지만 대상이나 얻을 점을 좁혀야 하는 후보, **우선순위 낮음**은 관련성이 낮거나 정보가 부족한 후보입니다. 그룹을 누르면 해당 후보만 보이고, 카드에서 Clef가 선택한 이유와 근거 범위(제목 또는 제목·공개 설명)를 확인할 수 있습니다. 조회수는 수집 순서와 그룹 안의 정렬에 사용합니다. 실제 클릭률과 유지율은 측정하지 않습니다.

서버가 최대 25개씩 묶어 두 요청까지 동시 처리하고 결과를 저장합니다. 탭을 닫아도 작업을 계속합니다. 프로세스가 재시작되거나 모델 응답이 일부 누락되면 **남은 영상 분류하기**로 완료 항목을 보존한 채 이어갑니다. 같은 시청자·제목·설명에 대한 결과는 재사용합니다. 마지막 검색과 진행 기록은 해당 날짜 보드의 `run`에 보관합니다.

개별 후보의 **도입부 개별 검토**를 누르면 공개 자막을 확인해 첫 30초를 검토합니다. 내 대본이 있으면 그 대본을 우선하고, 자막이 없거나 접근이 제한되면 제목으로 검토합니다. 원문과 근거 문장은 카드에서 펼쳐 확인할 수 있습니다.

Clef 연결에는 Workers AI 호출 권한이 있는 토큰과 계정 ID가 필요합니다. 서버 환경변수 `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` 또는 화면의 **Clef 연결**에 입력합니다. 탭에서 입력한 값은 요청 헤더로만 전달하며 저장하지 않습니다. YouTube 검색이나 직접 선택에는 Clef가 필요하지 않습니다.

**제작 선택 반영**: 같은 Clef 계정으로 이전 60일 동안 **제작**으로 고른 최근 영상(최대 10편)과 제목·공개 설명·채널이 비슷한 후보는 같은 시청자 적합도 그룹 안에서만 조금 앞에 놓입니다. 앞으로 당겨지는 정도는 조회수가 약 3배 많은 영상과 비슷한 수준까지로 제한되며, 적합도 그룹(우선 검토·각도 수정·우선순위 낮음)의 순서는 바뀌지 않습니다. 실제로 앞당겨진 후보에는 **앞에 둔 이유**가 표시됩니다. 당일 선택은 다음 날부터 반영됩니다.

이 반영은 내 Clef 계정 ID와 토큰을 **Clef 연결**에 모두 입력하고, 그 연결로 분류나 도입부 검토를 한 번 이상 마친 뒤부터 시작돼요. 연결을 비워 서버 공용 계정을 쓰면 내 선택을 기록하지도 반영하지도 않고 기존 순서 그대로 보여 드려요. 다른 계정이 같은 날 다른 영상을 제작으로 골라도 내 기록은 바뀌지 않아요. **수정**·**보류**는 감점하지 않으며, 그 결정을 한 계정이 그날 고른 제작 기록만 지워요. 토큰을 새로 바꾸면 이전 ‘제작’ 기록은 이어지지 않고 처음부터 다시 쌓여요. 같은 토큰을 함께 쓰는 사람의 선택은 한 사람의 기록으로 합쳐져요. 이 기능 때문에 Clef를 추가로 호출하지는 않아요.

운영 참고: 기록은 날짜 보드의 공용 선택과 별도로 `feedback-picks/<계정 키>/YYYY-MM-DD.json`에, 검증 표시는 같은 폴더의 `verified.json`에 있습니다. 계정 키는 계정 ID와 토큰을 함께 해시한 값이라 원문은 남지 않고, 계정 ID만으로는 다른 기록에 닿지 않습니다. 이 기록의 쓰기에 실패해도 Clef 결과와 날짜 보드 저장은 그대로 진행됩니다. 한 계정의 반영을 초기화하려면 해당 키 폴더(또는 `verified.json`)를 지우면 되고, 60일보다 오래된 날짜 파일은 지워도 순위에 영향이 없습니다. 한 번 검증된 조합은 만료되지 않으며, 토큰을 폐기해도 그 토큰 문자열을 가진 사람은 기록을 계속 읽고 쓸 수 있습니다. 기록은 공용 보드 저장이 끝난 뒤에 남기며, 실패하면 화면에는 기존 순서만 보이고 서버 로그에 `Could not record Clef feedback` 경고만 남습니다(이때 **보류**·**수정**이 실패하면 그 계정의 그날 제작 기록이 남을 수 있습니다). 현재 반영 꺼짐을 화면에 따로 표시하지는 않습니다.

**이 영상으로 결정**을 누르면 해당 날짜의 선택이 한 편으로 정해지고 스튜디오 프로젝트가 생성됩니다. 생성 시점의 내 제목·대본·시청자와 원본 참고 링크가 전달됩니다. 같은 후보를 다시 선택하면 기존 프로젝트를 엽니다. 원본 자막과 영상 파일은 내 프로젝트 대본이나 합성 소재로 복사하지 않습니다. 날짜별 후보와 결정은 기존 스튜디오 볼륨의 `daily-picks/YYYY-MM-DD.json`에 보관합니다.

같은 페이지에서 왼쪽 썸네일을 선택하면 오른쪽 분석만 바뀝니다. 제목·공개 설명을 다시 불러오거나 Clef를 재호출하지 않습니다. 후보 분포의 적합도 막대를 누르면 해당 영상만 모아 봅니다. ‘한 번 더 볼 후보’는 미분류·각도 수정·수정 결정을 모으고 제작·보류 결정을 제외합니다. 실제 제작 선택은 ‘이 영상으로 결정’에 저장됩니다. 새 검색·직접 추가·Clef 연결은 우측 상단 ‘검색·설정’에서 엽니다. 상단의 채널 수는 표시 이름 기준이며, 분류 시간은 저장된 작업 시작부터 종료까지의 차이입니다.

새 검색은 첫 페이지(최대 50편)의 메타데이터를 받으면 썸네일을 즉시 표시합니다. 서버는 앞선 영상을 25편씩 Clef에 보내면서 다음 YouTube 페이지를 동시에 가져옵니다. 수집 수는 중복 제거 후 저장된 영상 수이며, 분류 수에는 재사용할 수 있는 기존 판정도 포함됩니다. 새로 도착한 썸네일만 차례로 나타나고 모션 축소 설정에서는 즉시 표시합니다. 후속 페이지 수집 오류·서버 재시작 때에는 같은 날짜의 ‘수집·분류 이어가기’로 저장한 페이지 다음부터 이어갑니다.
