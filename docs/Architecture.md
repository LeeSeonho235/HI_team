# Architecture.md — 시스템 아키텍처

> v0.3 · 관련: [PRD.md](./PRD.md), [Wireframe.md](./Wireframe.md), [CLAUDE.md](./CLAUDE.md)
> v0.3 변경: PPT 입력 메인 경로, **분석(ANALYZE) 단계** 추가, 렌더링 **Remotion**, **강조 큐(cue) 시스템**, 오디오 믹싱, 아바타 제거.

---

## 1. 핵심 설계 원칙

1. **PPT는 디자인이 아니라 내용 재료.** PPTX에서 텍스트·표·이미지와 위치를 꺼내 구조화하고, 화면은 우리가 그린다. (원본 모드도 지원)
2. **씬(Scene) = 처리 단위.** 슬라이드 1장이 씬 1개 이상이 된다(글 많은 슬라이드는 분할). 대본·음성·클립을 씬 단위로 만들고 저장 → 부분 수정은 "그 씬만 다시".
3. **씬 → 강의(Lecture, 3~4분) → 시리즈.** 자르기는 강의 경계 이동 = 재조립(재렌더링 없음).
4. **화면은 "데이터(JSON) + 템플릿 코드"로 결정된다.** 같은 데이터는 항상 같은 결과 → 수정해도 디자인이 튀지 않는다. 생성형 영상(프롬프트 → 영상)은 이 성질이 없어 핵심 렌더링에 쓰지 않는다.
5. **말과 화면의 싱크는 타임스탬프로.** 대본 속 큐 마커 → TTS 문자 타임스탬프 → 화면 애니메이션 시각.
6. **단계별 결과 저장 + 해시 캐싱.** 실패·수정 시 그 단계부터. 같은 대본은 TTS 재호출 안 함.
7. **외부 AI는 Provider 뒤에, 개발은 Mock 기본.**
8. **검토 지점 + 자동 승인 모드.**

---

## 2. 전체 구성

```mermaid
flowchart LR
  U[브라우저<br/>Next.js] -->|REST| API[API 서버<br/>FastAPI]
  U <-->|SSE| API
  API --> DB[(PostgreSQL)]
  API -->|enqueue| Q[(Redis 큐)]
  Q --> W[Worker<br/>Python RQ]
  W --> DB
  W --> S[(Storage)]
  W --> LLM[Claude API<br/>텍스트 + 비전]
  W --> TTS[ElevenLabs 등<br/>타임스탬프 포함]
  W --> IMP[Import<br/>python-pptx · LibreOffice · pdftoppm]
  W -->|props JSON| REN[Renderer<br/>Remotion · Node]
  W --> FF[FFmpeg<br/>조립 · 믹싱 · 자르기]
  REN --> S
  U -->|재생/다운로드| S
```

| 구성요소 | 기술 | 이유 |
|----------|------|------|
| 프론트 | Next.js + TypeScript + Tailwind | 스튜디오 UI, 타임라인. **Remotion Player로 렌더 전 미리보기** 가능 |
| API | FastAPI + Pydantic v2 | LLM JSON 검증 |
| 큐 | Redis + RQ | 단순 |
| DB | PostgreSQL (테스트 SQLite) | |
| 가져오기 | python-pptx(요소·좌표·노트), LibreOffice headless(PPTX→PDF), pdftoppm(PDF→PNG), pdfplumber(PDF 글자 좌표) | 기업 현행 경로(PPT→PDF)와 동일 + 구조 정보 |
| 분석 | Claude (텍스트 + **슬라이드 이미지 비전**) | 유형 판별, 구조화, PDF 입력 보완 |
| 렌더링 | **Remotion** (React 영상 렌더링, Node 서비스) | 템플릿·애니메이션·자막·싱크를 코드로, 결과 결정적 |
| 조립·오디오 | FFmpeg | 클립 잇기, 배경음악 ducking, loudnorm, 자르기 |
| 이미지 업스케일 | Real-ESRGAN 등 (선택) | 저해상도 원본 이미지 보강 |

> Remotion 라이선스: 개인·소규모 팀 무료, 일정 규모 이상 회사는 유료 라이선스가 필요한 구조로 알려져 있음 → **W1에 공식 조건 확인**.

---

## 3. 파이프라인 (상태 머신)

```mermaid
stateDiagram-v2
  [*] --> IMPORT
  IMPORT --> ANALYZE
  ANALYZE --> PLAN_REVIEW: 점검 보고서 + 씬 계획
  PLAN_REVIEW --> SCRIPT: 승인
  SCRIPT --> SCRIPT_REVIEW
  SCRIPT_REVIEW --> TTS: 승인
  TTS --> SCENE_RENDER
  SCENE_RENDER --> LECTURE_ASSEMBLE
  LECTURE_ASSEMBLE --> DONE
  DONE --> SCRIPT_REVIEW: 부분 수정 (F8)
  DONE --> LECTURE_ASSEMBLE: 자르기/분할 (F9)
  PLAN_REVIEW --> ANALYZE: 재분석
  SCRIPT_REVIEW --> SCRIPT: 재생성
```

| Stage | 처리 | 출력 | 외부 |
|-------|------|------|------|
| IMPORT | PPTX→PDF→PNG(1920), 요소 추출(텍스트·표·이미지·좌표·폰트 크기), 노트 추출. PDF면 글자 좌표 | `slides[k].png`, `slides[k].elements`, `notes` | – |
| ANALYZE | 슬라이드 유형 판별 → 렌더 모드 결정 → 내용 구조화(키워드/상세 분리) → 씬 분할 → 강의 묶음 → 점검 항목 | `scenes[i].content`, `issues[]`, `lectures[]` | LLM(비전) |
| SCRIPT | 씬별 대본, 상세 설명은 대본으로, **큐 마커** 삽입, 강의 도입·예고 | `scenes[i].script` | LLM |
| TTS | 마커 제거 + 발음 정규화 → 합성 → 문자 타임스탬프 → 큐 시각 계산 | `audio.mp3`, `timestamps`, `cues[]` | TTS |
| SCENE_RENDER | Remotion에 props 전달 → 씬 클립 (음성 + 효과음 포함) | `clip.mp4` | – |
| LECTURE_ASSEMBLE | 클립 잇기 → 배경음악 ducking 믹스 → loudnorm → SRT | `lectures[j].mp4/.srt` | – |

- TTS, SCENE_RENDER는 씬별 병렬.
- 자르기: 씬 경계면 재조립만, 씬 중간이면 그 씬만 두 클립으로 나눠 재렌더.
- 남은 시간(P1): 단계별 평균 소요 × 남은 씬 수.

---

## 4. ANALYZE 상세 (품질 차별화의 핵심)

### 4.1 슬라이드 유형 → 렌더 모드

| 유형 (판별 기준) | 기본 모드 | 템플릿/처리 |
|-----------------|-----------|-------------|
| 글 중심 (글머리 목록, 문단) | **redesign** | `title_bullets`, `steps`, `two_column`, `cards` |
| 표 중심 | **redesign** | 숫자면 `chart`(막대/선), 아니면 `table` |
| 표지/섹션 구분 | **redesign** | `cover`, `section` |
| 그림 + 짧은 설명 | **redesign** | `image_focus` (원본 이미지 재사용) |
| 구조도·복잡한 도형·스크린샷 | **original** | 원본 PNG + 테두리 통일 + 영역 확대/스포트라이트 |
| 파싱 실패 | **original** | 동일 |

사용자는 씬마다 `redesign ↔ original` 토글 가능.

### 4.2 글 과다 처리 (Q3)

- 기준(초기값): 슬라이드 글자 수 > 150자, 글머리 > 5개, 최소 폰트 < 16pt → `too_much_text`
- 처리: LLM이 항목마다 **키워드(화면용, 15자 이내)** 와 **상세(대본용)** 로 분리 → 항목 6개 이상이면 2~3개씩 씬 분할(같은 `source_slide`), 또는 한 씬 안에서 순차 등장
- 원본 모드에서 분할이 필요하면 영역별 확대 씬으로 나눈다

### 4.3 점검 보고서 (Q7) — `issues[]`

| code | 감지 | 자동 조치 |
|------|------|-----------|
| `too_much_text` | 4.2 기준 | 키워드화 + 분할 |
| `low_res_image` | 이미지 실제 해상도 < 표시 크기 | 업스케일 |
| `typo_suspect` | LLM 맞춤법 점검 | 제안만 (자동 수정 X) |
| `low_contrast` | 글자/배경 대비 낮음 (원본 모드) | redesign 권장 |
| `complex_diagram` | 도형 다수·연결선 | original 모드 지정 |
| `parse_failed` | 요소 추출 실패 | original 모드 지정 |
| `no_content` | 빈 슬라이드/제목만 | 섹션 전환 씬으로 |

각 항목: `{scene_id, code, message, action_taken, user_override}`

---

## 5. 강조 큐(cue) 시스템 (Q1)

1. ANALYZE가 씬 화면 요소마다 id 부여: `e1`, `e2`, … (원본 모드는 PPTX 좌표의 bbox)
2. SCRIPT가 대본에 마커 삽입:
   `먼저 {{e1}}물리 계층부터 볼게요. 다음은 {{e2}}데이터 링크 계층인데요, …`
3. TTS 전에 마커를 제거하고 **마커가 있던 문자 위치**를 기록
4. TTS 문자 타임스탬프로 위치 → 초 변환 → `cues: [{t: 1.82, target: "e1", action: "highlight"}]`
5. Remotion 템플릿이 cue 시각에 맞춰 애니메이션:
   - redesign: 해당 요소 등장/강조, 나머지 흐림
   - original: bbox로 스포트라이트·확대(줌 인 → 아웃)
6. TTS가 타임스탬프를 주지 않으면 글자 수 비율로 추정. 실패 시 강조 없이 렌더.

action 종류: `appear`, `highlight`, `zoom`, `dim_others`, `chart_grow`

---

## 6. 데이터 모델

```mermaid
erDiagram
  PROJECT ||--o{ SOURCE_SLIDE : has
  PROJECT ||--o{ VERSION : has
  VERSION ||--o{ LECTURE : has
  LECTURE ||--o{ SCENE : contains
  SOURCE_SLIDE ||--o{ SCENE : "split into"
  VERSION ||--o{ ISSUE : reports
  VERSION ||--o{ JOB : runs
  PROJECT { uuid id string title string audience int lecture_minutes string source_path json settings }
  SOURCE_SLIDE { uuid id int index string png_path json elements text notes string kind }
  VERSION { uuid id int number string stage float total_cost_usd }
  LECTURE { uuid id int order string title string video_path string srt_path }
  SCENE { uuid id uuid source_slide_id int order string mode string layout json content text script string script_hash string audio_path float duration_sec json timestamps json cues string clip_path string status }
  ISSUE { uuid id uuid scene_id string code string message string action_taken bool overridden }
  JOB { uuid id uuid scene_id string type string status int attempts string error float cost_usd }
```

- `SCENE.mode`: `redesign` | `original`
- `SCENE.content` (redesign 예):
  ```json
  { "layout": "steps", "label": "SECTION 1 · 하위 계층",
    "title": "데이터는 아래로 내려간다",
    "elements": [ {"id":"e1","type":"step","text":"물리"}, {"id":"e2","type":"step","text":"데이터 링크"} ],
    "assets": [ {"id":"img1","path":"…/img1_upscaled.png"} ] }
  ```
- `SCENE.content` (original 예): `{ "png": "…/slide07.png", "regions": [{"id":"e1","bbox":[x,y,w,h]}] }`
- 대본 변경 → `script_hash` 변경 → audio·cues·clip 무효화. 화면만 변경 → clip만 무효화.
- VERSION: 부분 수정 시 새 버전, 바뀌지 않은 파일은 참조만.

---

## 7. Remotion 렌더러

```
renderer/                      # Node + Remotion
├─ src/Root.tsx                # Composition 등록: Scene
├─ src/Scene.tsx               # mode에 따라 Redesign / Original 분기
├─ src/layouts/                # cover section title_bullets steps two_column cards chart table image_focus
├─ src/original/Spotlight.tsx  # bbox 스포트라이트·줌
├─ src/subtitle/Subtitle.tsx   # 단어 싱크 자막
├─ src/theme/                  # 색·폰트·여백 토큰 (Pretendard)
└─ render.ts                   # CLI: props.json → clip.mp4
```

- 씬 1개 = Composition 1회 렌더 (`durationInFrames = ceil((audio + 앞뒤 여유) × 30)`)
- 입력 props: `{ content, mode, audioSrc, cues, words(자막용), sfx, theme }`
- 워커는 `node render.js --props scene.json --out clip.mp4` 호출 (또는 Remotion 렌더 서버)
- 프론트는 같은 컴포넌트를 **Remotion Player**로 띄워 렌더 전 미리보기 → 수정 반복이 빠름
- 섹션 전환 효과음은 씬 클립 안에 포함, 배경음악은 강의 조립 때 넣는다 (씬 경계에서 끊기지 않게)

---

## 8. FFmpeg 레시피

```bash
# (1) 강의 조립: 씬 클립 잇기 (같은 인코딩 파라미터)
ffmpeg -f concat -safe 0 -i lecture1_list.txt -c copy lecture1_voice.mp4

# (2) 배경음악 ducking: 음성이 나올 때 BGM 자동으로 낮춤 + 전체 음량 정규화
ffmpeg -i lecture1_voice.mp4 -stream_loop -1 -i bgm.mp3 -filter_complex \
 "[1:a]volume=0.15[bg];[bg][0:a]sidechaincompress=threshold=0.02:ratio=8:attack=20:release=400[duck];\
  [0:a][duck]amix=inputs=2:duration=first,loudnorm=I=-16:TP=-1.5:LRA=11[a]" \
 -map 0:v -map "[a]" -c:v copy -c:a aac -b:a 192k lecture1.mp4

# (3) 씬 중간 자르기: 해당 씬만 두 클립으로 (Remotion frameRange로 재렌더 또는)
ffmpeg -i clip05.mp4 -to 21.4 -c:v libx264 -c:a aac clip05a.mp4
ffmpeg -ss 21.4 -i clip05.mp4 -c:v libx264 -c:a aac clip05b.mp4
```

**SRT**: 단어 타임스탬프를 문장/구절 단위로 묶어 생성, 강의별 오프셋 누적. 화면 자막(Q6)은 Remotion이 그리고, SRT는 Udemy 업로드용으로 별도 출력.

---

## 9. 부분 수정 (F8)

```mermaid
sequenceDiagram
  participant U as 제작자
  participant API
  participant W as Worker
  U->>API: PATCH /scenes/5 {script 또는 content}
  API->>API: 새 VERSION (나머지 씬 참조)
  API->>W: (대본 변경 시) TTS(5) → RENDER(5) → ASSEMBLE(씬5의 강의)
  W->>W: script_hash 비교 → 바뀐 것만 처리
  W-->>U: SSE 진행 → 새 lecture2.mp4
```

---

## 10. API 엔드포인트 (초안)

| Method | Path | 설명 |
|--------|------|------|
| POST | `/projects` | 생성 (대상, 강의당 길이, 설정) |
| POST | `/projects/{id}/source` | PPTX/PDF 업로드 → IMPORT |
| GET | `/projects` | 목록 |
| POST | `/versions/{id}/run` | 현재 stage부터 실행 (`auto_approve`) |
| POST | `/versions/{id}/approve` | 검토 승인 |
| GET | `/versions/{id}/issues` | 점검 보고서 |
| PATCH | `/issues/{id}` | 자동 조치 취소(override) |
| GET/PATCH | `/scenes/{id}` | content·mode·script 수정 |
| POST | `/scenes/{id}/split` · `/merge` | 씬 분할·병합 |
| POST | `/scenes/{id}/rerender` | 이 씬만 재생성 |
| POST | `/versions/{id}/cuts` | 자르기 / 자동 분할 |
| GET | `/versions/{id}/events` | SSE 진행 |
| GET | `/versions/{id}/export?kind=udemy` | 강의별 MP4 + SRT + 제목 zip |
| GET | `/voices`, `/bgm` | 선택지 |

---

## 11. Provider 인터페이스

```python
class LLMProvider(Protocol):
    def generate_json(self, system: str, prompt: str, schema: type[BaseModel],
                      images: list[str] | None = None) -> BaseModel: ...   # 비전 입력 지원

class TTSProvider(Protocol):
    def synthesize(self, text: str, voice_id: str, settings: dict) -> TTSResult: ...
    # TTSResult(audio_bytes, duration_sec, char_timestamps | None, cost_usd)
```

구현: `ClaudeLLM`, `MockLLM` / `ElevenLabsTTS`, `OpenAITTS`(대안), `MockTTS`(무음 + 글자수 기반 가짜 타임스탬프 — **큐 시스템까지 무료로 테스트 가능**)

> 외부 API 스펙·요금은 공식 문서 확인 후 구현, 이 장에 날짜와 함께 기록.

---

## 12. 디렉터리 구조

```
edu-studio/
├─ docs/
├─ apps/web/                 # Next.js (+ @remotion/player 미리보기)
├─ renderer/                 # Remotion (7장)
├─ server/
│  ├─ api/  core/
│  ├─ pipeline/              # import_.py analyze.py script.py tts.py render.py assemble.py cli.py
│  ├─ providers/             # llm/ tts/ (+ mock)
│  ├─ media/                 # pptx_parse.py pdf_parse.py upscale.py ffmpeg.py srt.py cues.py
│  ├─ prompts/               # analyze.md script.md normalize.md typo.md
│  └─ worker.py
├─ assets/                   # bgm/ sfx/ icons/ fonts/ (상업 이용 가능 라이선스만)
├─ storage/
├─ samples/                  # good_deck.pptx bad_deck.pptx (블라인드 테스트용)
├─ docker-compose.yml        # postgres redis api worker renderer web
└─ .env.example
```

---

## 13. 비용 관리

- 외부 호출 `JOB.cost_usd` 기록 → 버전·강의 합계 (P4)
- `ENV=dev`면 Mock 강제, 실제 호출은 `--real` 또는 UI 토글
- TTS 캐시 키 `sha256(normalized_text + voice_id + settings)` — 큐 마커 위치만 바뀌면 TTS 재호출 없이 cue만 재계산
- 비전 분석은 슬라이드당 1회, 결과 캐시
