# Architecture.md — 시스템 아키텍처

> v0.3 · 관련: [PRD.md](./PRD.md), [Wireframe.md](./Wireframe.md), [CLAUDE.md](./CLAUDE.md)
> **v0.4 (2026-10-17)**: 구현 현황(0장) 추가, 실제 코드와 다른 이름·규칙 반영(5·7·12장). 아래 본문의 설계 중 아직 구현되지 않은 부분은 0장 표에서 "예정"으로 구분한다.
> v0.3 변경: PPT 입력 메인 경로, **분석(ANALYZE) 단계** 추가, 렌더링 **Remotion**, **강조 큐(cue) 시스템**, 오디오 믹싱, 아바타 제거.

---

## 0. 구현 현황 (2026-10-21, 테스트 1004개 통과)

| 설계(본문) | 상태 | 실제 파일 |
|-----------|------|-----------|
| 서버 뼈대, DB 모델 7개 | 완료 (API 라우트 없음) | `server/core/`, `server/api/main.py` |
| Provider 인터페이스 + Mock | 완료 | `server/providers/` |
| ClaudeLLM Provider | 완료 (11-2) | `server/providers/llm/claude.py` |
| ElevenLabsTTS Provider | 완료 (11-1) | `server/providers/tts/elevenlabs.py` |
| IMPORT: PPTX → JSON | 완료 | `server/media/pptx_parse.py`, `server/pipeline/import_.py` |
| IMPORT: PPTX → PNG | **미구현** (도구는 이제 서버에 있음: LibreOffice Impress·Draw, `pdftoppm`. Writer 는 없음) | – |
| 참고 자료 읽기 (SOURCES: TXT·MD·PDF·PPTX → 출처를 가리킬 수 있는 조각, 2026-10-23, 11-7) | 완료 (외부 호출 없음. 목차·대본 만들기는 다음 PR) | `server/pipeline/sources.py`, `server/media/source_parse.py`, `samples/sources/` |
| 강의 목차 (OUTLINE: 주제 + 자료 조각 → outline.json·outline.md, 핵심 내용마다 출처 조각 id, 사람이 outline.md 를 고쳐 apply·승인, 2026-10-23, 11-8) | 완료 (mock·가짜 응답으로만 시험, real 은 실행하지 않음. 장면 만들기는 다음 PR) | `server/pipeline/outline.py`, `server/pipeline/outline_md.py`, `server/prompts/outline.md`, `server/scripts/check_outline_rules.py` |
| 목차 → 설명형 장면 → 영상 (OUTLINE→SCENES→VIDEO: 승인된 목차만 받아 도입(섹션 미리 보기)·본문(핵심 내용마다)·정리 장면, 섹션 구분 장면 없음, navy, 장면마다 인용 조각을 대본 근거로, real 은 덱당 1회 호출 + 문제 장면만 1회 재요청, 2026-10-23, 11-9) | 완료 (mock 으로 끝까지 확인, real 은 가짜 응답으로만 시험) | `server/pipeline/outline_to_scenes.py`, `server/pipeline/outline_to_video.py`, `server/prompts/scenes_from_outline.md`, `server/scripts/check_video_rules.py` |
| 설명형 장면 → PPTX (SCENES→PPTX: 장면 하나 = 슬라이드 하나, 노트 = 대본(마커 제거), 글상자·도형·표·자유형 아이콘으로 고칠 수 있게, 기본 글꼴 맑은 고딕, `outline_to_video --pptx`, 2026-10-24, 11-10) | 완료 (외부 호출 없음. 다시 올리면 표 슬라이드는 건너뜀) | `server/pipeline/scenes_to_pptx.py`, `server/media/pptx_icons.py` |
| 슬라이드 → 씬 변환 | 완료 (규칙 기반 + LLM 번호 선택, 쓸 만한 그림이 있으면 `image_focus` 씬, S2: 템플릿 8종 선택 규칙과 후보 목록 연속 방지, D2-S: 섹션 번호로 팔레트 ID `theme` 배정, 11-4) | `server/pipeline/slides_to_scenes.py`, `server/prompts/keywords.md` |
| 대본 생성 (SCRIPT) | 완료 (문장 수 기반 분량 지시, 11-3) | `server/pipeline/script_gen.py`, `server/prompts/script.md` |
| 큐 계산 (마커 파싱·시각 계산·해시) | 완료 (5-1) | `server/media/cues.py` |
| 씬 렌더 (Remotion `Scene` 컴포지션: 템플릿 8개 `title_bullets`, `image_focus`(그림 비율별 레이아웃), `steps`, `cards`, `section_title`, `big_statement`, `definition`, `checklist`, 팔레트(theme) 4종(burgundy, teal, navy, orange; 서버가 섹션 번호로 ID를 배정해 `props.theme`로 넘김, 5-2), 씬 끝 페이드 아웃(설명형 5종은 대신 옆으로 밀려 들어오고 나가는 전환, 7장), 강조 큐 `highlight`. 설명형 5종 `explain_lines`, `explain_fanout`, `explain_table`, `explain_flow`, `explain_callout`은 서버 계약에도 들어가 장면 JSON으로 대본·음성·렌더·강의 조립까지 된다(2026-10-23, PPT 경로에서 고르는 규칙은 아직 없음, 5-2) | 완료 (5-2, 7) | `server/pipeline/scene.py`, `renderer/` |
| 강의 조립 (섹션 우선, 상한 240초) | 완료 | `server/pipeline/lecture.py` |
| 한 줄 명령 `deck_to_video` (라이브러리 함수 `run_deck_to_video` + 얇은 CLI, 기본 mock, real은 호출 전 예상·확인·상한, `status.json`·`deck_result.json`, 11-5) | 완료 (mock으로 good·bad 끝까지 확인, real은 실행하지 않음) | `server/pipeline/deck_to_video.py` |
| ANALYZE 고도화 (유형 판별, 점검 보고서) | 일부 (건너뛰기 판정만) | `slides_to_scenes.py`의 `plan.json` |
| 부분 수정, 자르기 | 예정 (씬 경계 시각은 `lectures.json`에 있음) | – |
| 자막, 배경음악 | 예정 | – |
| 웹 API (업로드 → 실행 → 상태 → 영상 받기, mock 전용, 파일 기반 작업 저장, 11-6) | 완료 (실제 렌더로 good_deck 끝까지 확인) | `server/api/` |
| 웹 화면 (업로드 → 진행 → 결과 재생, 예시 결과, 11-6 "웹 화면") | 완료 (빌드·프록시 확인, 화면은 브라우저에서 사람이 확인) | `src/`, `vite.config.js`, `server/api/register_result.py` |
| 작업 큐(Redis/RQ), real 실행 | 예정 | – |

현재 PPT 한 개를 영상으로 만드는 4단계 (각 단계는 따로 실행, 기본 mock):

```bash
# 저장소 루트에서
server/.venv/bin/python -m pipeline.import_ samples/good_deck.pptx --out tmp/deck/import                                # PPTX → slides.json
server/.venv/bin/python -m pipeline.slides_to_scenes tmp/deck/import/slides.json --out tmp/deck/scenes_in             # → scenes_input.json, plan.json
server/.venv/bin/python -m pipeline.script_gen tmp/deck/scenes_in/scenes_input.json --out tmp/deck/script              # → scenes.json (대본)
server/.venv/bin/python -m pipeline.lecture tmp/deck/script/scenes.json --out tmp/deck/lecture                         # → lecture_N.mp4, lectures.json
# 씬 1개만: server/.venv/bin/python -m pipeline.scene samples/scene_example.json --out tmp/scene
```

위 4단계를 한 줄로 잇는 명령 (기본 전부 mock, 무료. 자세한 규칙은 11-5):

```bash
server/.venv/bin/python -m pipeline.deck_to_video samples/good_deck.pptx --out tmp/deck_run          # → tmp/deck_run/{1_import,2_scenes,3_script,4_lecture}, status.json, deck_result.json
server/.venv/bin/python -m pipeline.deck_to_video samples/good_deck.pptx --out tmp/deck_run --dry-run # 1~2단계만: 씬 목록과 예상 호출, 외부 호출 0회
```

참고 자료를 조각으로 정리하는 단계 (주제 + 참고 자료 → PPT·영상 경로의 첫 단계, 외부 호출 없음, 11-7):

```bash
server/.venv/bin/python -m pipeline.sources samples/sources/security_rules.md samples/sources/security_rules_cp949.txt samples/sources/security_rules.pdf --out tmp/sources   # → tmp/sources/sources.json
```

강의 목차를 만들고 사람이 확인하는 단계 (기본 mock, real 은 호출 전 예상·확인·상한, 11-8):

```bash
cd server
.venv/bin/python -m pipeline.outline --topic "모래시계소프트 정보 보안 수칙" --sources ../tmp/sources/sources.json --minutes 5 --out ../tmp/outline   # → outline.json, outline.md
.venv/bin/python -m pipeline.outline_md apply ../tmp/outline/outline.md --sources ../tmp/sources/sources.json --approve --by 이름   # 고친 outline.md → outline.json, 확인 완료
```

승인된 목차를 설명형 장면과 영상으로 (기본 mock, real 은 호출 전 예상·확인·상한, 11-9):

```bash
cd server
.venv/bin/python -m pipeline.outline_to_video --outline ../tmp/outline/outline.json --sources ../tmp/sources/sources.json --out ../tmp/otv --dry-run   # 장면 목록과 예상 호출
.venv/bin/python -m pipeline.outline_to_video --outline ../tmp/outline/outline.json --sources ../tmp/sources/sources.json --out ../tmp/otv             # → 1_scenes, 2_script, 3_lecture, video_result.json
```

`slides_to_scenes`, `script_gen`은 `--llm mock|real`, `lecture`, `scene`은 `--tts mock|real`(`--voice`)을 받는다. real은 실제 API 비용이 든다.

### 서버 환경 제약 (dev-server-01)

| 항목 | 상태 | 대처 |
|------|------|------|
| Python 3.12, Node 22, npm, pnpm(corepack) | 있음 | – |
| `uv` | 없음 | `python3 -m venv server/.venv` + pip 사용 |
| `ffmpeg`, `ffprobe` | 없음 | Remotion 내장 도구 사용: `npx remotion ffprobe`, `npx remotion ffmpeg` |
| LibreOffice (`soffice`, Impress·Draw만, **Writer 없음**) | 있음 (2026-10-23 확인, 24.2) | 문서(.txt·.docx)는 변환 못 함. PPTX → PDF 는 가능. 시험용 PDF 는 PPTX 를 거쳐 만든다 (11-7) |
| poppler `pdftotext`, `pdfinfo`, `pdftoppm` | 있음 (24.02) | `pdftotext` 는 참고 자료 PDF 읽기(11-7)에 쓴다. PNG 변환(IMPORT 2단계)은 아직 미구현 |
| `fontconfig`, 한글 폰트(Nanum, Noto CJK) | 있음 | 렌더러는 여전히 `renderer/public/fonts`의 Pretendard 를 직접 로드 |
| Chrome Headless Shell | Remotion이 자동으로 내려받아 사용 가능 (확인됨) | – |
| 한글 폰트 | 시스템엔 없음 | `renderer/public/fonts`의 Pretendard를 렌더러가 직접 로드 |

### 설계 본문과 실제 코드의 차이

| 본문 | 실제 | 비고 |
|------|------|------|
| `elements.json` | `slides.json` (`--out` 폴더 안) | 이미지는 `media/`에 원본 그대로 저장 |
| 요소 좌표 `bbox` | `box` (1920×1080 기준 픽셀) | 이미지의 `display_size_emu`에만 EMU 원본 |
| `stats` 필드 | `char_count`, `paragraph_count`, `bullet_count`, `min_font_pt`, `table_count`, `image_count`, `empty_shape_count` | 판정(`too_much_text` 등)은 ANALYZE에서 |
| 글자 크기 상속 | 슬라이드에 직접 적힌 값만 읽고, 없으면 `null` | 추정해서 채우지 않음 |
| 숨긴 슬라이드 | 숨긴 슬라이드에만 `"hidden": true` (2026-10-26) | 숨기지 않은 슬라이드는 키가 없어 기존 `slides.json` 바이트 유지 |
| 패키지 관리 `uv` | venv + pip | `server/pyproject.toml` |
| 프론트 Next.js | 아직 없음 (루트에는 초기 Vite 프로토타입 `src/`가 있음) | 팀에서 방향 결정 필요 |

### 알려진 한계 (코드에 남아 있는 것)

- 모델이 마커 직후 공백을 빠뜨리는 경우가 있어(예: "통하려면{{e3}}프로토콜") 자막 단계에서 `clean_text` 공백 정리가 필요함 (TTS에 보내는 `clean_text` 자체는 글자 위치 때문에 정리하지 않음, 5-1장). 마커 위치(해당 글머리를 처음 말하는 구절 바로 앞)는 코드로 검증하지 못하므로 검토 화면에서 마커 앞뒤 문맥을 보여 줘야 함 (11-3)
- `cues.py`의 `warnings`와 `reason`은 `result.json`에만 기록됨 → 점검 보고서(ISSUE)로 연결 필요
- 글머리 입장 애니메이션(20·35·50프레임)과 큐 시각이 독립적이라 어긋날 수 있음 (큐는 음성 타이밍으로 계산되므로 지금은 그대로 둠)
- 렌더러 `title_bullets`의 글머리는 1~4개, `image_focus`는 그림 1장 + 캡션 0~3개(`renderer/src/types.ts`), `action`은 `highlight`만 지원. `steps`, `cards`, `section_title`은 PR B2에서 렌더러 구현이 들어와 계약(`server/media/templates.py`)의 5개 템플릿이 모두 렌더 가능했고, S1에서 `big_statement`, `definition`, `checklist`가 계약에 추가돼 8종이 됐다(`RENDERABLE`은 `frozenset(TEMPLATES)`가 아니라 8종을 적은 명시 집합이고, `renderer/src/Scene.tsx`의 `LAYOUTS` 키와 같은지 테스트가 확인한다). 렌더러가 지원하는 템플릿은 `remotion_render.supports`(= `RENDERABLE`)로 선언하고, `scene.py`와 `lecture.py`는 지원 밖 템플릿을 **TTS·렌더 전에** 거절하는 게이트를 그대로 갖고 있다 (검증 `validate_input`은 통과시킨다). 새 3종을 어느 슬라이드에 쓸지의 선택 규칙은 S2에서 들어왔다 (11-4 "템플릿 선택 규칙"). 다만 샘플 덱(good, bad, ch8)에서 실제로 걸리는 것은 `checklist` 1씬뿐이고 `definition`, `big_statement`는 합성 슬라이드 테스트로만 확인했다. 실제 PPT 로 오탐을 다시 봐야 한다
- `image_focus`는 그림 비율로 레이아웃을 고른다(7장). 확대 상한 2배의 흐림은 단색 도형 png로만 봤고(글자가 든 실제 그림으로는 못 봄) 흐리면 1.5배로 낮춘다. 애니메이션 gif/webp는 확인하지 않았다
- 그림 자격 기준(짧은 변 120px, 면적 8%, 로고 3장 반복)은 샘플 한 개(ch8)에 맞춘 약한 값이다. 코드도 LLM도 그림의 내용을 보지 못한다 (비전은 범위 밖, 11-3)
- 그룹 도형 처리는 구현했지만 샘플에 그룹이 없어 실제 파일로 검증 못 함
- 샘플 대본 `clean_text`가 허용 범위(55~75자)의 상한 75자 → 고칠 때 한두 글자 줄일 것
- Remotion 라이선스: 개인·직원 3명 이하 영리 조직·비영리·평가 목적은 무료, 그 외 조직은 유료(Company License). 학생 팀의 정확한 범주와 가격은 **미확인**(FAQ 확인 필요)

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

### 5-1. 구현된 규칙 (`server/media/cues.py`, 렌더러 `TitleBullets.tsx`)

**서버 쪽**
- 마커는 `{{e숫자}}` 형식만 인정한다. `{{ e1 }}`, `{{E1}}`, `{{x}}`, `{{}}`, 짝이 안 맞는 `{{` `}}`는 `CueMarkerError`.
- `clean_text`는 마커만 지우고 공백을 정리하지 않는다. TTS에는 이 텍스트만 보낸다 (정리하면 글자 위치가 어긋남).
- **발음 사전 (2026-10-23, `server/media/speech.py`, 사전 `server/media/pronunciation_ko.json`)**: TTS로 보내기 직전에만 `clean_text`의 영어 단어를 사전대로 바꾼 **음성 글자(speech text)**를 만든다(예: `GET은` → `겟은`). 대본, `clean_text`, 자막은 원래 글자 그대로다. 대소문자를 구분하고, 앞뒤가 영어 글자나 숫자가 아닐 때만 바꾼다(`GETTER`, `get`, `HTTP2`는 그대로, `HTTP/2`, `JSON-RPC`의 앞 단어는 바꿈). 긴 단어가 먼저다(HTTPS > HTTP). 바꾼 구간(원래 `[a,b)`, 음성 `[c,d)`)으로 마커 위치를 음성 글자 위치로 옮기고(바꾼 단어 안쪽이면 그 단어의 음성 시작), 기존 `compute_cues`를 그대로 쓴다. **사전에 걸리는 단어가 없으면 음성 글자 = `clean_text`이고 큐·음성 요청·props·result가 바이트까지 예전과 같다.** ElevenLabs 캐시 키, 글자 수 상한, 비용 기록, 씬 `result.json`의 `char_count`는 음성 글자 기준(ElevenLabs가 세는 글자)이다. 대본 분량 검사(`script_gen`)는 지금처럼 `clean_text` 기준. 사전 고치기: `words`에 `"단어": "발음"`을 추가하고 `cd server && .venv/bin/pytest -q tests/test_speech.py`(사전 단어 목록을 확인하는 테스트도 같이 고친다). 단어를 추가하면 그 단어가 든 씬은 음성 캐시가 새로 만들어진다(크레딧).
- 마커의 `char_index` = 마커 제거 후 텍스트에서의 글자 위치(0부터). 시각 `t` = 그 위치 글자의 `start`.
- 마커가 맨 끝이면 마지막 글자의 `end`를 `t`로 쓴다. `t`는 소수 셋째 자리로 반올림, `t` 오름차순.
- 같은 id가 중복되면 첫 번째만 쓰고 경고. 타임스탬프가 `None`이거나 글자 수와 개수가 다르면 큐를 만들지 않고 `reason`을 돌려준다 (틀린 시각으로 강조하느니 강조를 안 함).
- `script_hash` = `clean_text`의 sha256. 마커 위치만 바뀌면 같은 해시.
- 경고는 반환값의 `warnings`에만 담는다 (logging 사용 안 함).
- 마커 id는 `e숫자`면 되고 개수는 제한이 없다. 씬마다 대본에 있어야 할 마커 수는 항목 수 N(0~4, 그림이 있으면 그림이 `e1`)이며 `script_gen.validate_script`가 확인한다 (`server/media/templates.py`). `cues.py`는 개수와 무관하다.

**렌더러 쪽**
- 입력: `cues: [{ "t": 초, "target": "e1", "action": "highlight" }]`. 글머리 i의 id는 `e{i+1}`.
- 없는 id, 음수·범위 밖 `t`, 지원하지 않는 action은 조용히 버린다. `cues`가 없으면 기존과 동일하게 렌더.
- 전환 약 0.3초(9프레임), 모든 움직임은 `useCurrentFrame` 기반. 강조 = 색(버건디) + 크기 1.08배(왼쪽 기준), 나머지는 불투명도 0.35.

### 5-2. 씬 파이프라인 (`server/pipeline/scene.py`)

```
대본 → parse_markers → MockTTS(clean_text) → compute_cues
     → 영상 길이 = 음성 길이 + 0.8초 → props.json → npx remotion render → clip.mp4
```

- 영상 길이를 넘는 큐는 버리고 `warnings`에 기록. 큐 계산이 실패해도 강조 없이 영상은 만든다.
- **그림 씬 (`template: image_focus`)**: 입력 `image: {"path": "media/<이름>.<ext>"}` (입력 JSON 기준 상대경로, png/jpg/jpeg/gif/webp 소문자). `media/images.py`가 절대경로·`..`·역슬래시·확장자·입력 폴더 밖 링크(`resolve()`)·크기(20MB)를 거절하고, Pillow로 실제 형식이 확장자와 같은지 확인하며 폭·높이를 **바이트에서** 읽는다 (입력 JSON의 값은 믿지 않는다). 그림은 `public/images/img_<sha8>.<ext>`에 복사하고 `props.image = {src: "images/img_<sha8>.<ext>", width, height}` (`--public-dir` 기준, 오디오와 같은 방식). `public/images`는 매 실행 비우고 다시 쓴다. 강조 id는 그림이 `e1`, 캡션이 `e2..`.
- **화면 종류와 대본 캐시 (S2)**: 대본 프롬프트에는 템플릿 이름이 아니라 **화면 종류**가 들어간다 (`script_gen.build_prompts`의 `kind`). `title_bullets`, `cards`, `steps`, `section_title`은 같은 `items`/`none`이라 서로 바꿔도 프롬프트와 대본·TTS 캐시 키가 그대로다. `big_statement`, `definition`, `checklist`는 `screen:`·`markers:` 섹션이 달라 **이 템플릿으로 바뀐 씬은 대본 캐시를 새로 만든다** (테스트 `test_scene_prompts_do_not_depend_on_template_except_for_the_three_new_ones`).
- **설명형 장면 (2026-10-23, 서버 PR)**: `TEMPLATES`에 5종(`explainer=True`, 항목 수 lines 1~4, fanout 2~4, table 2~4, flow 2~4, callout 1~2)을 넣고 `RENDERABLE`은 13종이다. 마커 수 = `bullets` 개수(e1..eN)이고 `hub`, `badge`, `columns`는 마커가 없다. 화면 글 한도는 글자 수가 아니라 줄 수다: `server/media/text_budget.py`가 `renderer/src/explainer/textBudget.ts`를 그대로 옮긴 것이고, 계약은 "가장 작은 글자 단계로 들어가는지"다(제목 한 줄 포함). 추가 필드 검사(`server/media/explainer.py`의 `check_explainer`)는 `script_gen.validate_slides`와 `scene.validate_input`이 같이 쓴다: 필수 필드(`hub`, `badge`, `columns`, `cells`), 모양과 값(`cells` 행 x 열 `check|x|none`, `tones` `normal|warn`, `tone` `warn|info`, 선택 배열 길이 = `bullets` 길이), 다른 템플릿에 설명형 키가 있으면 거절. **거절하지 않는 것**: 아이콘 이름이 `renderer/src/icons/catalog.json`(271개) 밖이면 `null` + 경고 `icon_unknown`, 밑줄 `marks`가 그 문장 안에 없거나 12자를 넘으면 `null` + 경고 `mark_dropped`(렌더러도 이 경우 아이콘·밑줄 없이 그린다). 경고는 `script_gen`의 `result.json` `explainer_warnings`와 씬 `result.json` `warnings`에 남는다. props 순서는 `template, title, label?, theme, bullets, <설명형 필드>, audioSrc, durationInSeconds, slideIn, slideOut, cues`이고 기존 8종의 props 는 바이트까지 그대로다. 설명형에 `theme`이 없으면 `navy`(`EXPLAINER_DEFAULT_THEME`). **장면 전환**: `lecture.slide_flags`가 렌더 전에 **덱(입력) 순서**로 정한다: `slideIn` = 앞 씬이 설명형, `slideOut` = 뒤 씬이 설명형. 강의 경계는 보지 않는다(강의 나누기는 렌더 뒤이고 다시 렌더하지 않는다, 규칙 9). 그래서 설명형끼리 강의가 나뉘면 앞 강의는 밀려 나간 흰 화면으로 끝나고 다음 강의는 밀려 들어오며 시작한다. 입력의 `slideIn`·`slideOut`은 덮어쓰고, 설명형이 아닌 씬의 `in.json`에는 키가 없다. `pipeline.scene`으로 씬 하나만 렌더하면 둘 다 `false`. 같은 예시 입력·기대값 파일 `shared/explainer_text_budget_cases.json`(56개)을 `server/tests/test_text_budget_shared.py`와 `node --experimental-strip-types renderer/scripts/check-text-budget.mjs`가 읽고, 두 쪽 `--dump` 결과는 바이트까지 같다. 예시는 `samples/explainer_example.json`(7씬, 설명형 6 + `section_title` 1).
- **렌더러 지원 게이트**: `remotion_render.supports`에 없는 템플릿은 `run_scene`이 TTS 호출 전에, `run_lecture`가 첫 씬을 렌더하기 전에 `RenderError`로 거절한다. 지금은 8개 템플릿이 모두 `RENDERABLE`이라 거절되는 것이 없고, 게이트 테스트는 `supports`를 monkeypatch로 좁혀서 확인한다. 주입한 가짜 렌더러는 `supports`가 없어 모든 템플릿을 받는다. 새 템플릿은 `TEMPLATES`, 렌더러 구현, `RENDERABLE`을 함께 추가한다.
- **`label`** (선택): 입력의 `label`(비어 있지 않은 40자 이내 문자열)이 있으면 props로 넘긴다(`title` 다음 키, 없으면 키 자체가 없다). 모든 템플릿이 받지만 지금은 `section_title`만 화면에 표시한다.
- **`theme`** (선택, D2-S): 입력의 `theme`은 **팔레트 ID**여야 한다. 허용 목록은 `media/templates.py`의 `PALETTE_IDS = ("burgundy", "teal", "navy", "orange")`(순환 순서) 한 곳이고 `renderer/src/theme/palettes.ts`의 `PaletteId`와 같아야 한다(테스트가 파일 텍스트로 비교). 문자열이 아니거나 목록 밖이면(`"#800020"`, `"red"`, 대소문자·공백 다름 포함) `SceneInputError`로 렌더·TTS 전에 거절한다(임의 색 문자열 불가). 통과하면 props에서 **`label` 다음 키**로 넘긴다(`template, title, label, theme, bullets …`, label이 없으면 `title` 바로 뒤). 없으면 키 자체가 없어 기존 props와 같다. `script_gen.validate_slides`도 같은 목록으로 검증하고(앞뒤 공백은 떼서 통과), `script_gen`·`lecture`는 씬 dict를 그대로 넘기므로 코드 변경이 없다.
- **렌더 캐시 지문**: `props.json` + `public/audio` + **`public/images`(파일명과 바이트)** + 렌더러 소스. 그림이 없는 씬의 지문은 변경 전과 같은 식이다. 다만 `renderer/src`가 바뀔 때마다(`Scene` 컴포지션, `ImageFocus`, 이후 씬 끝 페이드 아웃·`image_focus` 개선 PR, B2의 theme·`steps`·`cards`·`section_title`) **기존 클립 캐시(`clip.fingerprint`)는 첫 실행에서 한 번 무효화되어 다시 렌더된다** (의도된 동작, 오류 아님).
- `lecture`: 씬마다 `scenes/NN/media/`로 그림을 복사하고 `in.json`에는 그 폴더 기준 상대경로를 쓴다 (`..` 없음). 렌더·TTS 전에 모든 씬의 템플릿 지원 여부와 그림 파일 존재를 한 번에 확인한다. 컴포지션 ID는 `Scene`(`COMPOSITION_ID`), 기존 `TitleBullets` 컴포지션도 renderer에 남아 있다.
- 오디오는 `renderer/public`이 아니라 `tmp/scene/public/audio/scene.wav`에 두고 `--public-dir`로 전달 (`renderer/` 안 건드림). 폰트는 `tmp/scene/public/fonts` → `renderer/public/fonts` 심볼릭 링크, 생성 후 실제로 열리는지 검증.
- `tts`와 `render`를 인자로 받아 테스트에서 가짜로 바꿔 끼운다. 렌더 실패 시 `RenderError`에 stdout·stderr 원문 포함.
- **`deck_to_video`가 쓰는 방식 (11-5)**: `run_lecture`(안의 `run_scene`)에 `tts`(호출·캐시 적중을 세는 감싸개), `render`(씬 하나를 렌더할 때마다 진행 콜백을 부르는 감싸개)를 그대로 넘긴다. 감싸개는 `last_cached`·`last_duration_estimated`·`supports`를 안쪽으로 전달하므로 위의 캐시 표시, 음성 길이 출처, 렌더러 지원 게이트가 그대로 동작한다. 기존 모듈은 한 줄도 바뀌지 않았다.
- 결과: `tmp/scene/clip.mp4`, `props.json`, `result.json`(clean_text, 큐, warnings, reason, 영상 길이), `timing.json`(자막용, 아래)
- **`timing.json` (자막용, 2026-10-23, 씬마다 항상)**: 원래 글자(`clean_text`) 기준으로 글자마다 음성 시각을 준다. 한 줄 JSON.

  | 키 | 값 |
  |---|---|
  | `version` | `1` |
  | `clean_text` | 마커를 지운 원래 대본 글자 (`result.json`의 `clean_text`와 같음, 공백 정리 안 함) |
  | `speech_text` | 실제로 TTS에 보낸 글자 (사전에 안 걸리면 `clean_text`와 같음) |
  | `source` | `measured`(ElevenLabs 타임스탬프) \| `estimated`(타임스탬프 없음) \| `mock` |
  | `chars` | `[[시작초, 끝초], ...]`, 길이 = `clean_text` 글자 수, 소수 셋째 자리. 사전으로 바꾼 단어는 그 단어의 글자 모두에 **음성 구간 전체**(첫 음성 글자 시작 ~ 마지막 음성 글자 끝)가 들어간다. 타임스탬프가 없거나 글자 수가 안 맞으면 `null` |
  | `reason` | `chars`가 `null`인 이유, 아니면 `null` |
  | `replacements` | `[{"word": "GET", "say": "겟", "clean": [a, b], "speech": [c, d]}]` (`clean_text[a:b]`, `speech_text[c:d]`, 끝 미포함). 없으면 `[]` |

  **용어집 (2026-11-05, `media/speech.py`의 `Lexicon`, `build_lexicon`, `job_lexicon`)**: 사람이 등록한 읽는 법을 공통 사전 위에 겹친다(뒤가 우선: 공통 사전 < 계정 용어집(다음 단계) < 이 영상 용어집). 형식은 공통 사전과 같은 `{"words": {...}, "phrases": {...}}`(둘 다 선택, 다른 키는 거절). `deck_to_video`·`outline_to_video`·`lecture`의 `--glossary 파일.json`으로 넣으면 결과 폴더에 `glossary.json`으로 보관하고, `--glossary` 없이 다시 돌리거나 장면을 고칠 때(`edit_scene`, 진짜 음성 예상 `real_speech_plan` 포함)도 그 파일을 쓴다. `voice_compare --glossary`로 등록 전후를 들어 볼 수 있다. 용어집 내용 지문(`Lexicon.digest`)이 강의 단계 재사용 키에 들어가 용어집이 바뀌면 강의 단계만 다시 돌고, 음성 글자가 바뀐 씬만 음성 캐시를 새로 만든다. **용어집이 없으면 `glossary.json`이 생기지 않고 키·음성 글자·결과가 예전과 같다.** 영상을 만든 뒤 읽는 법만 고치기: `apply_glossary_edit`(`python -m pipeline.edit_scene <결과 폴더> --word ElevenLabs=일레븐랩스 [--remove-word 낱말] [--dry-run]`)가 `glossary.json`을 고치고, 음성 글자가 바뀌는 씬(옛 표와 새 표로 바꾼 음성 글자 비교)만 다시 만든다. 대본(`scenes.json`)은 그대로이고, 실패하면 용어집을 되돌린다. 지금 대본에 없는 낱말이면 저장만 한다(기록 없음). `edits/history.json`에는 `kind: "glossary"`, `scenes`, 등록·삭제 개수만 남기고 낱말은 `edits/glossary/NNNN.json`에 둔다. 읽는 법이 맞는지 찾는 도구: `python -m pipeline.pron_check <결과 폴더|scenes.json>`(사전·용어집으로 바꾼 뒤에도 남은 영어 낱말, 대문자 약어·영어+숫자에는 한 글자씩 추천 읽기, 참고용).
  발음 사전 `server/media/pronunciation_ko.json`은 `words`(영어 단어, 앞뒤가 영어·숫자가 아닐 때)와 선택 키 `phrases`(한글이 든 낱말·구절, 띄어쓰기 한 칸 포함, 2026-10-25)를 같이 적용하고 긴 항목을 먼저 바꾼다. 구절은 **어절 첫머리에서만** 바꾸고 뒤에 조사·어미가 붙어도 된다(`넣으면서` → `너으면서`, `집어넣으면`은 그대로). 영어·숫자로 끝나는 구절은 뒤에 영어·숫자가 이어지면 그대로(`파쇄함 BC`). 구절도 `replacements[].word`에 원래 글자로 남는다. `phrases`가 비어 있으면 결과는 이전과 바이트까지 같다.

  자막은 `clean_text`를 문장(또는 줄)으로 나눈 뒤 첫 글자의 `chars[i][0]`부터 마지막 글자의 `chars[j][1]`까지 보여 주면 된다. 공백 글자도 시각을 가진다. 시각은 씬 클립 기준(0초 = 씬 시작)이고, 강의 안의 시각은 `lectures.json`의 `scene_boundaries[].start`를 더한다. 렌더 캐시 지문에는 들어가지 않는다.
- **문장 사이 쉼 실험 (2026-10-24, 쓰지 않음, 코드 없음)**: 마침표 뒤 쉼이 짧다는 피드백으로 (A) 문장 끝 `<break time="0.35s" />`, (B) 문장마다 따로 만들어 무음을 넣고 잇기(`previous_text`/`next_text`, 여운·숨소리 유지와 빌리기, 바탕 소리까지)를 씬 2로 들어 봤으나 모두 부자연스러워 코드를 뺐다. 측정에서 알게 된 것: ElevenLabs 문장 조각은 끝 여운(-47~-61dB) 길이가 0~0.48초로 제각각이고, 여운 없이 말소리에서 끊기거나 말소리로 바로 시작하는 조각이 있다. 남긴 것: 설명형 대본 끊어 읽기 규칙(`script.md` 끝 `rules:explain_pace`: 쉼표·마침표 없이 30자 넘게 쓰지 않기, 짧은 낱말은 쉼표만으로 3개 넘게 나열하지 않기. `script_gen.pace_violations`가 soft `run_too_long`, `comma_list`로 기록만 하고 재요청하지 않는다).
- **렌더 동시 작업 수**: `remotion render`에 `--concurrency=N`을 붙인다. `N`은 환경변수 `RENDER_CONCURRENCY`(설정 `render_concurrency`), 없으면 `min(2, 코어 수)`. 코어 수(`scene.cpu_limit`)는 Remotion과 같이 CPU 친화도와 cgroup v2 `cpu.max` 할당량(위로 올라가며 가장 작은 값) 중 작은 값이다. 1~코어 수 밖이면 TTS 전에 `RenderError`(Remotion도 코어 수보다 큰 값은 거절한다). dev-server-01은 계정 할당량이 3 CPU(`user-1008.slice/cpu.max` = `300000 100000`)라 Remotion 기본값도 2이고 최대 3이다. 동시 작업 수는 프레임을 바꾸지 않아 렌더 캐시 지문에 넣지 않는다. 측정 (2026-10-23, `explain_fanout` fixture 20초 600프레임 PNG, 번들 1회, nice 15): 1개 43.4초, 2개 21.2초, 3개 14.6초. 렌더 중 anon 증가는 0.25, 0.29, 0.35 GiB이고, 600프레임 sha256은 세 값과 2개 재실행이 모두 같았다. 번들(webpack)은 씬마다 다시 만들며 1회 약 2초, anon +0.5 GiB(캐시가 있을 때).
- **`pipeline.lecture` 실행 전 확인 (2026-10-23)**: `--dry-run`은 씬별 대본 글자, 음성 글자(사전 적용 후), 바꾼 단어, (real이면) 음성 캐시 적중을 표로 보여 주고 끝난다(외부 호출 0회, 키 불필요, 파일 안 씀). `--tts real`은 같은 표를 보여 준 뒤 확인을 받는다: `--yes`가 없고 터미널이 아니면 종료 코드 2, 거절도 2. 캐시 미스 글자 합계가 `--max-chars`(기본 2,500, `deck_to_video`와 같음)를 넘으면 호출 전에 종료 코드 2. mock은 표를 보여 주지 않고 예전처럼 바로 실행한다. 이미 있는 대본(`scenes.json`)에서 일부 씬만 다시 음성을 만들 때 쓴다(같은 음성 글자는 캐시 적중이라 0자).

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

> **템플릿 계약 (항목 수 일반화)**: 렌더러에 넘기는 props 타입은 `renderer/src/types.ts`, 템플릿별 항목 수 범위와 강조 id 규칙은 `server/media/templates.py`(서버 쪽 검증)다. 서버 없이 템플릿을 만들 때 쓰는 예시 props는 `renderer/fixtures/`. `title_bullets` 1~4개, `image_focus` 0~3개(+그림), `steps` 2~4개, `cards` 2~4개, `section_title` 0개(+선택 `label`), `big_statement` 1개, `definition` 2개(e1 용어, e2 정의), `checklist` 2~4개이고 모두 구현돼 있다. 화면 글 길이 한도는 템플릿·위치별로 다르다(11-4 표). 강조 대상 id 규칙은 `renderer/src/cueTargets.ts`와 `expected_markers`가 같다.
>
> **구현 현황 (#5, #6)**: Remotion 4.0.536 + React 19.0.0 (버전 고정), 패키지 관리는 `pnpm`(`renderer/package.json`). 컴포지션 `TitleBullets` 1개(1920×1080, 30fps), 폰트는 `@remotion/fonts`의 `loadFont`로 `public/fonts`의 Pretendard(woff2)를 로드. 렌더: `cd renderer && pnpm make-wav && pnpm render`. 프레임 정확성 검증은 mp4 바이트 비교가 아니라 **프레임 PNG의 sha256 비교** (인코더 정보 때문에 mp4 바이트는 매번 달라질 수 있음). `pnpm`이 esbuild 빌드 스크립트를 막는 `ERR_PNPM_IGNORED_BUILDS` 경고가 나오지만 렌더에는 영향 없고 `approve-builds`는 승인하지 않았다.
>
> **구현 현황 (`image_focus`, 2026-10-18)**: 컴포지션이 둘이다. `Scene`(1920×1080, 30fps, `template`으로 레이아웃 선택. 모르는 템플릿은 예외로 렌더 실패)은 서버가 쓰고(`COMPOSITION_ID`), 기존 `TitleBullets`는 ID와 설정 그대로 유지한다. `ImageFocus`는 최소 구현: 제목, 그림(contain, 테두리가 그림에 붙도록 크기를 직접 계산), 캡션 0~3개(오른쪽 열), cue 강조(그림 `e1`, 캡션 `e2..`; 강조 색·크기·흐림은 `TitleBullets`와 같은 `cueState`를 쓴다). `TitleBullets.tsx`는 `export` 키워드만 추가했다 (본문 변경 없음). 시험용 그림은 우리가 생성한 단색 도형 png(`pnpm make-images` → `public/images/fixture_*.png`, git 제외)이고 fixture는 `renderer/fixtures/image_focus_*.json`.
> **회귀 확인 (서버 Chrome, `remotion render --sequence`로 프레임 PNG 전체의 sha256)**: 편집 전 기준값 360프레임(`props.example.json`, `fixtures/title_bullets_1/3/4.json` 각 90프레임)은 두 번 렌더해 360/360 일치(결정적). 편집 후 `TitleBullets` ID 360/360, `Scene` ID 360/360이 기준값과 일치. `durationInFrames`는 두 ID가 같다(기본 90프레임 3.00초, `durationInSeconds` 4.5이면 135프레임). `pnpm typecheck` 통과.
> **씬 전환 (Scene 래퍼) 와 image_focus 개선 (PR B1)**: `Scene.tsx`는 템플릿 이름 -> `{레이아웃, 배경색}` 표(`LAYOUTS`)로 분기하고(새 템플릿은 한 줄 추가, 표에 없으면 렌더 실패), 레이아웃 위에 **페이드 아웃 오버레이**를 얹는다: 마지막 8프레임(약 0.25초, 프레임 `N−7..N−1`)에서 그 템플릿 배경색이 0→1로 덮는다. 페이드 전 프레임에는 오버레이를 그리지 않아 앞부분은 이전과 픽셀까지 같고, 오디오는 건드리지 않는다(영상 끝 0.8초 무음 패딩 안). 씬 사이 전환은 크로스 디졸브(xfade)가 아니라 이 씬 안 효과다: 이어 붙이기가 `-c copy`(규칙 9)이고 이 FFmpeg 빌드에 xfade가 없다. 강조 대상 개수는 `src/cueTargets.ts`의 `cueTargetCount`가 한 곳에서 정한다(`templates.py`의 `expected_markers`와 같은 규칙).
> `ImageFocus`: 캡션이 있을 때 그림 비율로 레이아웃을 고른다. `side`(그림 왼쪽, 캡션 오른쪽 열)와 `stack`(그림이 본문 폭 1600까지 커지고 캡션은 아래 가로 한 줄) 중 계산한 그림 면적이 stack 쪽이 1.25배 이상일 때만 stack(대략 가로세로비 2.4 이상, 예: 858×181). 확대는 최대 2배. 그림은 흐리게 하지 않고(opacity 항상 1) 평소 옅은 회색 테두리, e1 강조 때 악센트 테두리·그림자·약 1.024배 확대; 흐려지는 쪽은 다른 캡션(바닥 0.5)이다. `TitleBullets.tsx`와 `Root.tsx`는 바뀌지 않았다.
> **회귀 확인 (B1, 같은 방식)**: 편집 전 기준값(TitleBullets 360 + Scene title_bullets 4종 360 + 4.5초 135 + image_focus 4종 360 = 1215프레임, `tmp/c_check/b_baseline_sha.txt`)은 두 번 렌더해 1215/1215 일치(결정적). 편집 후 `TitleBullets` ID 360/360 일치. `Scene` ID title_bullets 4종은 332/360 일치, 바뀐 28프레임은 각 fixture의 83~89번뿐; 4.5초(135프레임)는 128~134번 7프레임만 바뀌고 길이는 같다. 새 Scene 기준은 `tmp/c_check/b_after_sha.txt`. 클립 캐시는 `renderer/src`가 바뀌어 첫 실행에서 한 번 무효화된다.


> **템플릿 3개와 팔레트 (PR B2)**: `steps`(가로 번호 카드 2~4개, 화살표, 카드 줄 뒤의 연한 색 띠), `cards`(2개는 2장, 3개는 한 줄 3장, 4개는 2x2, 강조 카드는 악센트 테두리·그림자), `section_title`(어두운 배경, `label`이 있을 때만 표시, 큰 제목, 악센트 선, 마커 0개). `steps`와 `cards`의 강조되지 않은 카드는 불투명도 바닥 0.6(`shapes.tsx`의 `CARD_DIM_OPACITY`). `steps`는 큐가 한 번이라도 시작된 단계(지나간 단계)가 악센트 외곽선을 유지한다. 입장 간격은 카드 사이 10프레임. 도형(번호 원, 화살표, 아이콘 자리)은 SVG·CSS로 그리며 외부 에셋이 없다. 아이콘 자리는 지금 기하 도형(원·네모·삼각형·마름모)이 순서대로 채워져 있고, 나중에 실제 아이콘으로 바꿀 자리다. 템플릿별 배경: 흰색 단색(`title_bullets`, `image_focus`, `cards`), 흰색 + 연한 색 띠(`steps`), 어두운 배경(`section_title`).
> **색 구조 (theme)**: 색은 컴포넌트에 직접 쓰지 않고 `src/theme/palettes.ts`의 `Theme`(주색 `primary`, 보조색 `secondary`, 배경 `bg`, 글자색 `text`, 강조색 `accent`, + `border`, `shadowRgb`, 어두운 배경용 `dark`)에서 `useTheme()`로 읽는다. `Scene`이 `props.theme`(팔레트 ID, 선택)로 `resolveTheme`을 호출해 `ThemeProvider`로 내려보내고, 모르는 ID나 생략은 기본 팔레트(`burgundy`)다. 팔레트는 현재 4종이고(아래 D2-R), 서버가 섹션 번호로 팔레트 ID(색이 아닌 ID)를 배정해 `props.theme`로 넘긴다(D2-S). 새 팔레트는 `PALETTES`에 한 줄을 더한다. `TitleBullets.tsx`는 수정하지 않아 `tokens.ts`의 `COLORS`를 계속 직접 읽고, 버건디 팔레트의 `bg`·`text`·`accent`는 그 `COLORS`를 참조해 값이 어긋나지 않는다.
> **회귀 확인 (B2, 같은 방식)**: 편집 전 기준값(`TitleBullets` ID 4종 360 + `Scene` title_bullets 4종 360 + `Scene` image_focus 4종 360 = 1080프레임, `tmp/c_check/b2_baseline_sha.txt`)은 두 번 렌더해 1080/1080 일치(결정적). theme 도입 후와 새 템플릿 추가 후 모두 1080/1080이 기준과 일치한다(`TitleBullets` ID 360/360, `Scene` title_bullets 360/360, image_focus 360/360). 새 템플릿 fixture 8개(steps_2/3/4, cards_2/3/4, section_title 라벨 있음/없음) 720프레임도 두 번 렌더해 일치한다. `renderer/src`가 바뀌었으므로 **기존 클립 캐시(`clip.fingerprint`)는 첫 실행에서 한 번 무효화되어 모든 씬이 다시 렌더된다** (의도된 동작, 오류 아님).

> **템플릿 3개 추가 (R1, 렌더러만)**: `big_statement`(주색 전면 배경에 핵심 문장 1개, 제목은 위쪽 작은 라벨, 큐 e1은 글자색 전환 + 밑줄 선이 늘어남), `definition`(화면을 세로로 가름: 왼쪽 패널에 용어 e1, 오른쪽에 정의 문장 e2, 큐 e1이면 왼쪽 패널이 주색으로 참), `checklist`(체크박스 2~4줄, 큐가 시작되면 칸이 채워지고 체크가 그려진 뒤 유지됨). 글자 크기는 글자 수에 대한 **단계 함수**이고 DOM 측정·랜덤·시각 함수는 쓰지 않는다. 시작 한도(최악 한국어 fixture 로 확인): big_statement 40자, definition 용어 15자·정의 45자, checklist 항목 24자. 어두운 계열 배경 토큰은 `Theme.strong`(`bg` = 버건디 주색, `text` 흰색, `accent` 연한 분홍)이고 기존 버건디 값은 바꾸지 않았다. **서버 계약(`templates.py`의 `TEMPLATES`, `RENDERABLE`)에는 아직 없다**: 서버가 이 템플릿을 고르거나 렌더하는 것은 S1 이후다. fixture 와 확인 방법은 `renderer/fixtures/README.md`.
> **회귀 확인 (R1, 같은 방식)**: 편집 전 기준값(`Scene` 17종 + `TitleBullets` ID 4종 = 21개 렌더, 1,890프레임)을 두 번 렌더해 일치(결정적)를 확인했고, 편집 후 21개 전부 기준과 일치한다. `TitleBullets.tsx`, `Root.tsx`는 diff 0줄이다. `renderer/src`가 바뀌었으므로 **기존 클립 캐시(`clip.fingerprint`)는 첫 실행에서 한 번 무효화되어 모든 씬이 다시 렌더된다** (의도된 동작, 오류 아님).

> **팔레트 4종 (D2-R, 렌더러만)**: `PALETTES`에 `teal`(주색 #0F766E), `navy`(#1E3A8A), `orange`(#C2410C)를 더했다(`burgundy`는 한 글자도 안 바꿈). 허용 ID 목록 타입은 `PaletteId`(`palettes.ts`, `types.ts`에서 다시 내보냄). `Scene`이 `props.theme`으로 `resolveTheme`을 호출하고 모르는 ID·생략은 `burgundy`다. 이제 `TitleBullets.tsx`도 `useTheme()`로 색을 읽는다(색 참조만 변경; Provider 밖인 `TitleBullets` 컴포지션은 Context 기본값 = burgundy라 같은 모습). `tokens.ts`의 `COLORS`는 burgundy의 bg·text·accent 값 출처로 남는다. 서버는 D2-S에서 섹션 번호로 팔레트 ID를 배정해 `props.theme`로 넘기고 있다. WCAG 대비비(코드로 계산, 기준 4.5 이상, 조정 없이 모두 통과):
>
> | 항목 | burgundy | teal | navy | orange |
> |---|---|---|---|---|
> | (a) text / bg | 17.40 | 17.40 | 17.40 | 17.40 |
> | (b) 흰 글자 / primary (definition 패널, steps 강조 카드, big_statement 배경) | 10.83 | 5.47 | 10.36 | 5.18 |
> | (c) accent / bg | 10.83 | 5.47 | 10.36 | 5.18 |
> | (d) dark.text / dark.bg | 18.41 | 17.03 | 17.85 | 17.72 |
> | (e) dark.accent / dark.bg | 7.43 | 11.51 | 9.90 | 10.51 |
> | (참고) strong.accent / strong.bg | 8.21 | 4.86 | 8.49 | 4.52 |
> | (참고) accent·primary / secondary | 9.51 | 4.84 | 8.99 | 4.63 |
>
> 새 팔레트에서 `accent`는 `primary`와 같은 값이다(burgundy와 같은 방식): 강조는 글자색(text → accent)·테두리·그림자 변화로 구분한다. 어두운 배경은 팔레트마다 다르다(`section_title`은 `dark.bg`, `big_statement`는 주색 전면 `strong.bg`).
> **회귀 확인 (D2-R, 같은 방식)**: 편집 전 기준값(`Scene` 26개(fixture 25 + `props.example`) + `TitleBullets` ID 4개 = 30개 렌더, 3,240프레임)을 두 번 렌더해 3240/3240 일치(결정적). 편집 후 기본 theme에서 3240/3240 일치(`TitleBullets` ID 360/360, `Scene` 2880/2880). 새 기준값: 팔레트 4종 x 대표 fixture 8종 = 32개 렌더 3,480프레임(`tmp/c_check/d2_pal_sha.txt`, 두 번 렌더해 일치). 비교 시트는 `tmp/c_check/d2_palette_sheet.png`. `renderer/src`가 바뀌었으므로 **기존 클립 캐시(`clip.fingerprint`)는 첫 실행에서 한 번 무효화되어 모든 씬이 다시 렌더된다** (의도된 동작, 오류 아님).

> **흰 배경 템플릿 세로 밀도 개선 (D3, 렌더러만)**: `title_bullets`, `checklist`, `cards`, `steps`는 내용이 위쪽 절반에 몰리고 글자가 작았다(측정: title_bullets 1개 콘텐츠 하단 y 444로 안전 영역 940까지 496px 빔, cards 4개는 하단 962로 안전 영역을 22px 넘음). 이제 콘텐츠 블록(포인트 선 + 제목 + 본문)을 안전 영역 높이(800px, y 140~940)의 flex 컨테이너 안에서 수직 중앙에 두고 시각 중심이 위로 30px 오도록 했다(`layouts/density.ts`). 크기는 항목 수별 단계 상수이고(DOM 측정·랜덤·시각 함수 없음) 제목 스타일(96px)은 그대로다. 본문 글자: title_bullets 88/80/72/64px(1~4개, 18자 초과는 56), checklist 76/70/64px(2~4개, 13~18자는 -4, 19자 이상 56), cards 72/60/52px(2~4개, 카드 영역 높이 480으로 통일), steps 64/56/44px(카드 높이 440, 띠 540). 제목·cue 타이밍·흐림 바닥·체크 유지·팔레트 동작은 그대로다.
> **해시 정책**: `Scene`의 `title_bullets`는 새 파일 `layouts/TitleBulletsV2.tsx`를 쓰고(`Scene.tsx`의 `LAYOUTS` 키 `title_bullets`는 그대로), 레거시 `TitleBullets.tsx`(컴포지션 ID `TitleBullets`)는 수정하지 않았다. cue·애니메이션 보조 함수는 `TitleBullets.tsx`에서 import해 공유한다. 새 파일을 둔 이유: 옵션으로 넣으면 레거시 파일을 고쳐야 해서 ID의 프레임 보존을 구조적으로 보장할 수 없다.
> **회귀 확인 (D3, 같은 방식)**: 편집 전 기준값(`Scene` fixture 25개 + `props.example` + `TitleBullets` ID 4개 = 30개 렌더, 3,240프레임, `tmp/c_check/density_base`)은 두 번 렌더해 3240/3240 일치(결정적). 편집 후 `TitleBullets` ID 360/360, `image_focus` 450/450, `section_title` 180/180, `big_statement` 360/360, `definition` 300/300 일치. 의도대로 바뀐 것: `Scene`의 `title_bullets`, `checklist`, `cards`, `steps`(+`props.example`)의 모든 렌더에서 마지막 페이드 완료 프레임(가장 끝 1프레임, 배경색 단색)을 뺀 나머지 프레임 전부. `renderer/src`가 바뀌었으므로 **기존 클립 캐시(`clip.fingerprint`)는 첫 실행에서 한 번 무효화되어 모든 씬이 다시 렌더된다** (의도된 동작, 오류 아님). 최악 길이 fixture(`title_bullets_worst_4` 15자x4, `checklist_worst_4` 24자x4, `cards_4`, `steps_4`)는 넘침이 없음을 눈으로 확인했다.

> **설명형 템플릿 2개 (explainer, 렌더러만, 2026-10-23)**: `explain_lines`(짧은 문장 1~4개가 자기 큐 시각에 하나씩 나타나고 옆에 선 아이콘, 큐가 시작되면 핵심어 `marks`에 밑줄이 그려짐)와 `explain_fanout`(왼쪽 중심 개념 `hub`(마커 없음)에서 오른쪽 항목 2~4개로 곡선 화살표가 그려지고 항목이 나타남). 흰 배경 고정, 포인트 색은 `theme.primary` 하나(설명형 권장 팔레트 navy, burgundy·orange 는 경고 빨강과 가까워 비권장), 경고만 빨강 `#C81E1E`(`tones: "warn"`). 토큰은 `src/theme/explainer.ts`(지금 말하지 않는 요소의 흐림 `dimOpacity`는 기본 1 = 흐리지 않음). 아이콘은 Lucide 1.54.0 에서 허용 목록 45개만 발췌한 `src/icons/lucide.ts`(npm 의존성 없음, 라이선스 `src/icons/LUCIDE-LICENSE.txt`, `assets/LICENSES.md`), 목록 밖·빈 값·`null`은 아이콘 없음.
> **글 길이 한도와 글자 크기 단계** (`src/explainer/textBudget.ts`, 서버 계약은 이 규칙을 그대로 옮긴다): 줄 수는 글자 폭 추정(em)으로 `keep-all` 줄바꿈을 흉내 내 센다. 폭은 Pretendard 실측(한글 음절 모두 0.864em)보다 크게 잡는다: 한글 0.88, 공백·문장부호(`.,!:;'"()[]-/·`) 0.5, 그 외 1, ℃㎞ 1.5em. 그래서 흉내 낸 줄 수 ≥ 실제 줄 수다. 한 줄 폭(em) = 글 폭(px) / 글자 크기. **글자 크기는 단계 중 들어가는 가장 큰 값을 고르고, 계약 한도는 "가장 작은 단계로 들어가는지"다.** 넘는 입력은 서버가 거절해야 하고, 렌더러는 가장 작은 단계(lines 는 40px)로 덜 넘치게만 그린다.
>
> | 위치 | 글 폭 | 단계 (글자 크기/줄 높이) | 들어가는 조건 | 계약 한도 |
> |---|---|---|---|---|
> | `explain_lines` 본문 | 1360px | 48/70 한 단계 | 문장당 2줄, 합계 6줄 (70x6 + 48x3 = 564 <= 624, y 316~940) | 48px 에서 위 조건 |
> | `explain_fanout` 중심 개념 | 456px (상자 520 = 테두리 4x2 + 안쪽 여백 28x2 + 456, 높이 = 2x(40+4) + 줄 수 x 줄 높이) | 56/70 -> 48/60 -> 42/53 | 2줄 이하이고 가장 긴 띄어쓰기 덩어리가 한 줄 폭 이하 (단어 중간에서 끊기 전에 글자를 줄인다) | 42px 에서 위 조건 |
> | `explain_fanout` 항목 | 576px (항목 칸 716 = 아이콘 64 + 36 + 576 + 오른쪽 여백 40, x 1044~1760) | 48 -> 44 -> 40 (줄 높이 70 고정) | 장면의 모든 항목이 한 줄 (48px 12em, 44px 13.1em, 40px 14.4em) | 40px 에서 위 조건, 항목 2~4개 |
> | 제목 | 1600px | 60 한 단계 | 한 줄 (26.7em) | 같음 |
>
> `explain_lines`의 44px 단계는 넣지 않았다: 같은 6줄 입력(`ex_lines_fit_6`)을 48과 44로 비교하면 글 아래 끝이 y 876 -> 841 로 35px 올라갈 뿐이고 한 줄이 길어져 덜 빽빽해 보이지 않는다. 48px 6줄도 안전 영역 아래와 64px 떨어지고, 44 를 넣으면 계약이 약 9% 더 긴 글을 받아 여백 목표와 반대가 된다. 강의 안 글자 크기는 본문 48, 제목 60, 중심 개념 56/48/42, 항목 48/44/40 이다. 다시 넣으려면 `STEPS.lines`에 한 줄을 더한다(비교 프레임 `tmp/c_check/ex_fix_cmp/ex_lines_body_48_vs_44.png`).
>
> 예시 입력과 기대값 (서버 PR 의 테스트로 옮긴다. "한글 n자"는 띄어쓰기 없는 한글 n자):
>
> | 함수 | 입력 | 기대값 |
> |---|---|---|
> | `estimateLines(text, 1360/48)` | 한글 32자 / 한글 33자 | 1 / 2 |
> | `estimateLines(text, 1360/48)` | "API는 프로그램끼리 정해진 규칙대로 주고받는 창구예요" | 1 |
> | `longestWordEm` | "관계형데이터베이스시스템 분산트랜잭션처리구조" | 10.56 |
> | `hubStep` | "API", "결제 API", "관계형데이터베이스" | 56px, 1줄, ok |
> | `hubStep` | "클라우드 서비스 모델 세 가지 비교" | 56px, 2줄, ok |
> | `hubStep` | "관계형데이터베이스시스템" (12자) | 42px, 1줄, ok |
> | `hubStep` | "관계형데이터베이스시스템 분산트랜잭션처리구조" | 42px, 2줄, ok |
> | `hubStep` | "관계형데이터베이스관리체계" (13자, 42px 한 줄 10.86em 초과) | 42px, ok false (거절) |
> | `itemStep` | ["날씨 앱","지도","결제"], [한글 12자,"지도"], [한글 13자,"지도"] | 48px, ok |
> | `itemStep` | [한글 14자,"지도"] / [한글 16자,"지도"] | 44px / 40px, ok |
> | `itemStep` | [한글 17자,"지도"] / ["날씨 앱"] (1개) | ok false (거절) |
> | `linesStep` | 한글 64자, 64자, 32자, 32자 | 48px, 줄 [2,2,1,1], ok |
> | `linesStep` | 한글 65자, 64자, 32자, 32자 / 64자, 64자, 33자, 32자 | ok false (합계 7줄) |
> | `linesStep` | 한글 20자 x 5 (5개) | ok false (문장 수) |
>
> **임시 분리 (서버 PR 이후에도 렌더러는 그대로)**: 서버 PR(2026-10-23)에서 `RENDERABLE`에 5종을 넣었고, `test_templates`는 `LAYOUTS` 키와 `EXPLAINER_LAYOUTS` 키를 합친 집합(겹침 없음)을 `RENDERABLE`과 비교한다. 렌더러의 두 표는 아직 합치지 않았다(합치면 `renderer/src`가 바뀌어 모든 클립 캐시가 무효화되고 기준 프레임을 다시 비교해야 한다). 아래는 처음 분리할 때의 기록이다. 두 템플릿은 `Scene.tsx`의 `LAYOUTS`가 아니라 `src/explainer/layouts.tsx`의 `EXPLAINER_LAYOUTS`에 있고 `Scene`이 `LAYOUTS[name] ?? EXPLAINER_LAYOUTS[name]`로 찾는다. `test_templates`의 "`LAYOUTS` 키 = `RENDERABLE`" 확인을 지키기 위한 임시 분리이며, 서버 계약(`TEMPLATES`, `RENDERABLE`)에 두 템플릿을 넣는 서버 PR에서 두 표를 합치고 `test_templates`를 함께 고친다. 그 전까지 서버는 이 템플릿을 모르므로 렌더 전에 거절한다.
> **회귀 확인 (explainer, 같은 방식)**: 편집 전 기준값(`Scene` fixture 27개 + `props.example` + `TitleBullets` ID 4개 = 32개 렌더, 3,420프레임, `tmp/c_check/ex_base1`)은 두 번 렌더해 3420/3420 일치(결정적). 첫 구현 후와 글자 크기 단계 수정 후 모두 3420/3420 일치(32/32 렌더). 새 fixture 12개(`ex_*`, 2,190프레임)를 두 번 렌더해 2190/2190 일치, 전 프레임에서 안전 영역(x 160~1760, y 140~940) 밖 픽셀 0. 중심 상자 테두리 안쪽과 글자 사이는 최소 38px(요구 28), 항목 글 끝과 안전 영역 오른쪽 끝 사이는 최소 62px(요구 40). 대표 프레임과 비교 시트는 `tmp/c_check/frames/ex_*`, `ex_contact_sheet.png`, 고치기 전후 비교 `ex_fix_before_after.png`. `renderer/src`가 바뀌었으므로 **기존 클립 캐시(`clip.fingerprint`)는 첫 실행에서 한 번 무효화되어 모든 씬이 다시 렌더된다** (의도된 동작, 오류 아님).

> **설명형 장면 3개와 아이콘 목록 확장 (explainer 2차, 렌더러만, 2026-10-23)**: 1차와 같은 규칙(`EXPLAINER_LAYOUTS`에 등록, `bullets` = 큐 항목 e1..eN, 추가 정보는 같은 길이의 선택 배열, 글자 크기 단계 2~3개와 "가장 작은 단계로 들어가는지" 한도, 흐림 1.0, 경고만 빨강, `interpolate`만).
> - `explain_table`(체크 표): `columns` 열 이름 2~4개(마커 없음, 제목과 함께 보임), `bullets` 행 이름 2~4개(e1..eN), `cells` 행 x 열의 `"check" | "x" | "none"`, `tones` 행마다(warn 이면 그 행의 엑스가 빨강). 행이 자기 큐에 나타나고 칸 표시(체크 = 포인트 색 `circle-check`, 엑스 = 회색 `circle-x`, 빈칸)가 왼쪽부터 4프레임 간격으로 커지며 나타난다. 행 이름 칸 620px, 열 칸 {2: 320, 3: 280, 4: 240}px, 머리 줄 80, 행 높이 {2: 160, 3: 140, 4: 120}(4행이면 아래 끝 y 876). **`checklist`와 다른 점**: checklist 는 목록 하나를 차례로 체크해 가는 진행 표시(결국 모든 칸이 체크), explain_table 은 행 x 열 비교로 칸마다 체크·엑스·빈칸이 데이터로 정해진다.
> - `explain_table` 글 칸 표(2026-11-20): `cells` 대신 `texts`(행 x 열 문자열, 빈칸 허용, 하나 이상은 글)를 받는다. 둘을 함께 주면 거절. 행 이름 칸과 열 칸을 같은 폭 `floor(1600 / (열 수 + 1))`(2열 533, 3열 400, 4열 320px)으로 나누고 열 이름·칸 글은 왼쪽 정렬, 칸 글은 본문 색 500 굵기로 표시처럼 왼쪽부터 차례로 나타난다. 글 크기는 `tableTextStep`. `cells` 표는 화면·계약 모두 그대로다.
> - `explain_flow`(흐름): `bullets` 단계 2~4개, `icons`, `tones`(warn 이면 테두리·들어오는 화살표·아이콘 `triangle-alert`가 빨강). 단계 상자 {2: 520, 3: 440, 4: 320}px(테두리 4, 안쪽 여백 28, 위 아이콘 64, 아래 글 2줄 이내)가 간격 96 으로 가로 가운데 정렬. 첫 단계는 큐에 나타나고, 다음 단계부터는 큐에 앞 단계에서 오는 화살표가 12프레임 동안 그려진 뒤 6프레임 후 단계가 나타난다. 지금 단계는 글자가 포인트 색, 상자 아래 막대. **`steps`와 다른 점**: steps 는 번호 붙은 채움 카드가 정해진 간격으로 나타나는 순서 목록, explain_flow 는 말에 맞춰 화살표가 먼저 그려지고 다음 단계가 나타나는 흐름(데이터 이동, 원인 -> 결과)이고 번호 대신 아이콘을 쓰는 선 스타일이다.
> - `explain_callout`(강조): `badge` 큰 강조 라벨("중요", "주의", 마커 없음), `bullets` 문장 1~2개, `marks` 밑줄 핵심어, `tone` 장면 단위 `"warn" | "info"`(기본 info: 포인트 색 + `info`, warn: 빨강 + `triangle-alert`). **`label`을 쓰지 않는 이유**: `label`은 제목 위 작은 섹션 라벨(`section_title`의 "SECTION n · 이름")이라 서버가 장면마다 섹션 라벨을 채우면 강조 라벨 자리에 섹션 이름이 크게 나올 수 있다. 상자는 본문 폭 전체(x 160~1760, 테두리 4, 안쪽 여백 40), 첫 줄 아이콘 80 + 라벨, 그 아래 문장(라벨 글자 시작 위치에 맞춤, 글 폭 1384px)이 큐에 나타나고 8프레임 뒤 밑줄.
>
> | 위치 | 글 폭 | 단계 (글자 크기/줄 높이) | 들어가는 조건 | 계약 한도 |
> |---|---|---|---|---|
> | `explain_table` 행 이름 | 560px | 48/70 -> 44/70 -> 40/70 | 장면의 모든 행 이름이 한 줄 (40px 14em = 띄어쓰기 없는 한글 15자) | 40px 에서 위 조건, 행 2~4개, 열 2~4개, `cells` 모양과 값 |
> | `explain_table` 열 이름 | {2: 264, 3: 224, 4: 184}px | 40/48 -> 36/44 -> 32/40 | 장면의 모든 열 이름이 한 줄 (32px 에서 4열 6자, 3열 7자, 2열 9자) | 32px 에서 위 조건 |
> | `explain_table` 글 칸 표(`texts`) | {2: 477, 3: 344, 4: 264}px (행 이름·열 이름·칸 글 같은 폭) | 행 이름 48/70 -> 44/70 -> 40/70, 열 이름 40/48 -> 36/44 -> 32/40, 칸 글 40/48 -> 36/44 -> 32/40 | 행 이름·열 이름 한 줄, 칸 글 두 줄 이내이고 단어 중간에서 끊기지 않음 | 가장 작은 단계에서 위 조건, 행 2~4개, 열 2~4개, `texts` 모양, 글 있는 칸 1개 이상 |
> | `explain_flow` 단계 | {2: 456, 3: 376, 4: 256}px | 48/60 -> 44/56 -> 40/52 | 모든 단계가 2줄 이하이고 가장 긴 띄어쓰기 덩어리가 한 줄 폭 이하 (40px 에서 낱말 4단계 7자, 3단계 10자, 2단계 12자) | 40px 에서 위 조건, 단계 2~4개 |
> | `explain_callout` 라벨 `badge` | 720px | 80/96 -> 72/86 -> 64/77 | 한 줄 (64px 11.25em = 12자), 비어 있지 않음 | 64px 에서 위 조건 |
> | `explain_callout` 문장 | 1384px | 56/80 -> 48/70 (넘으면 40/58 로 덜 넘치게만) | 문장당 2줄, 합계 4줄 (48px 한 줄 28.8em = 32자) | 48px 에서 위 조건, 문장 1~2개 |
>
> 예시 입력과 기대값 (`tableStep`, `flowStep`, `calloutBadgeStep`, `calloutStep`, 서버 PR 의 테스트로 옮긴다. "한글 n자"는 띄어쓰기 없는 한글 n자):
>
> | 함수 | 입력 | 기대값 |
> |---|---|---|
> | `tableStep` 행 이름 | 한글 13자 / 14자 / 15자 / 16자 | 48 / 44 / 40 / ok false |
> | `tableStep` 열 이름 (4열) | 한글 5자 / 6자 / 7자 | 40 / 32 / ok false |
> | `tableStep` 열 이름 (3열, 2열) | 7자 / 8자, 9자 / 10자 | ok / false, ok / false |
> | `tableStep` | 행 1개 / 열 5개 / `cells` 길이가 열 수와 다름 / 칸 값 `"yes"` | ok false |
> | `flowStep` (4단계) | 낱말 7자 / 8자 | 40px 1줄 ok / ok false |
> | `flowStep` (3단계, 2단계) | 낱말 10자 / 11자, 12자 / 13자 | ok / false, ok / false |
> | `flowStep` | 1단계 / 5단계 | ok false |
> | `calloutBadgeStep` | "주의", 10자 / 11자 / 12자 / 13자 / 빈 값 | 80 / 72 / 64 / ok false (64px 2줄) / ok false |
> | `calloutStep` | 28자 / 29자 | 56px [1] / 56px [2], ok |
> | `calloutStep` | 64자 + 64자 | 48px [2, 2], ok |
> | `calloutStep` | 65자 + 1자 / 문장 3개 | ok false (40px 로 그림) |
>
> **아이콘 목록 271개** (기존 45개 이름과 경로 데이터는 바이트까지 그대로): 기준은 개수가 아니라 "그 분야에서 뜻이 확실히 통하는 것". 이름·분야·뜻은 `src/icons/catalog.json`(서버가 아이콘을 고를 때 쓰는 기준)이고, `src/icons/lucide.ts`는 손으로 고치지 않고 `node scripts/extract-lucide.mjs <lucide-static 1.54.0 패키지 폴더>`로 다시 만든다(원본 받는 방법은 스크립트 머리). 스크립트는 원본 버전이 1.54.0 이 아님, 목록 이름이 원본에 없음, 허용 밖 태그(`polygon` 등), 이름 중복, 기존 45개 누락 중 하나라도 있으면 아무것도 쓰지 않고 종료 코드 1로 끝난다. 1.54.0 에서 이름이 바뀐 것은 새 이름을 쓴다(`building`, `trash`, `fingerprint-pattern`, `face-slightly-smiling`, `face-slightly-frowning`, `rotate-ccw-clock`, `waves-horizontal`), `navigation`은 `polygon` 태그라 뺐다. 확인용 한 장: `tmp/c_check/frames/ex2_icons_sheet.png`.
>
> | 분야 | 수 | 아이콘 뜻 |
> |---|---|---|
> | 사람과 조직 | 21 | `user` 사람, `users` 사람들, `user-plus` 가입, `contact` 연락처, `id-card` 신분증, `building` 회사, `briefcase` 업무, `handshake` 협력, `crown` 리더, `award` 수상, `baby` 아기, `accessibility` 접근성, `hand-heart` 봉사, `landmark` 기관, `network` 네트워크, `file-user` 이력서, `user-check` 합격, `user-round-search` 채용, `medal` 자격증, `briefcase-business` 취업, `circle-user` 프로필 |
> | 시간과 일정 | 13 | `clock` 시간, `calendar` 일정, `calendar-check` 예약, `calendar-clock` 마감, `calendar-days` 달력, `alarm-clock` 알람, `hourglass` 대기, `timer` 타이머, `rotate-ccw-clock` 이력, `repeat` 반복, `sunrise` 아침, `moon` 밤, `coffee` 휴식 |
> | 돈과 비즈니스 | 36 | `credit-card` 결제, `shopping-cart` 장바구니, `chart-column` 통계, `wallet` 지갑, `banknote` 현금, `coins` 동전, `piggy-bank` 저축, `receipt` 영수증, `store` 상점, `trending-up` 상승, `trending-down` 하락, `chart-pie` 비율, `chart-line` 추이, `dollar-sign` 달러, 외화, `percent` 퍼센트, `tag` 가격, `package` 상품, `truck` 배송, `factory` 공장, `gift` 선물, `calculator` 계산, `presentation` 발표, `chart-candlestick` 주식, `bitcoin` 암호화폐, 비트코인, `hand-coins` 투자, `badge-dollar-sign` 수익률, `vault` 금고, `gem` 자산, `shield-plus` 보험, `badge-percent` 할인, `chart-bar` 막대그래프, `kanban` 칸반, `gavel` 법률, `signature` 서명, `headset` 고객센터, `shopping-bag` 쇼핑 |
> | 문서와 학습 | 20 | `book-open` 책, `graduation-cap` 졸업, `file-text` 문서, `folder` 폴더, `lightbulb` 아이디어, `notebook-pen` 필기, `pencil` 작성, `clipboard-list` 목록, `library` 도서관, `bookmark` 책갈피, `file-check` 검토완료, `files` 파일들, `school` 학교, `quote` 인용, `highlighter` 강조, `ruler` 측정, `file-spreadsheet` 표, `languages` 언어, `clipboard-check` 승인, `pen-tool` 디자인 |
> | 과학과 의료 | 19 | `flask-conical` 실험, `microscope` 현미경, `atom` 원자, `dna` 유전자, `test-tube` 시험관, `brain` 뇌, `heart-pulse` 심박, `stethoscope` 진찰, `pill` 약, `syringe` 주사, `hospital` 병원, `activity` 신호, `thermometer` 온도, `magnet` 자석, `telescope` 망원경, `radiation` 방사능, `bone` 뼈, `ambulance` 구급차, `bandage` 치료 |
> | 자연과 환경 | 21 | `cloud-sun` 날씨, `sun` 해, `cloud-rain` 비, `cloud-lightning` 번개, `snowflake` 눈, `wind` 바람, `leaf` 친환경, `tree-pine` 나무, `sprout` 성장, `flower` 꽃, `mountain` 산, `waves-horizontal` 바다, `droplet` 물, `flame` 불, `zap` 전기, `recycle` 재활용, `earth` 지구, `fish` 물고기, `bird` 새, `paw-print` 동물, `umbrella` 우산 |
> | 이동과 장소 | 17 | `map-pin` 위치, `map` 지도, `compass` 방향, `car` 자동차, `bus` 버스, `train-front` 기차, `plane` 비행기, `ship` 배, `bike` 자전거, `footprints` 걸음, `route` 경로, `signpost` 이정표, `house` 집, `hotel` 숙박, `fuel` 주유, `luggage` 여행, `circle-parking` 주차 |
> | 기기와 IT | 50 | `smartphone` 스마트폰, `monitor` 모니터, `server` 서버, `database` 데이터베이스, `cloud` 클라우드, `globe` 인터넷, `wifi` 와이파이, `settings` 설정, `code` 코드, `terminal` 터미널, `plug` 연결, `laptop` 노트북, `tablet` 태블릿, `keyboard` 키보드, `mouse` 마우스, `printer` 프린터, `cpu` 프로세서, `hard-drive` 저장장치, `router` 공유기, `bluetooth` 블루투스, `battery` 배터리, `usb` USB, `camera` 카메라, `headphones` 헤드폰, `bot` 인공지능, `app-window` 앱, `qr-code` QR코드, `git-branch` 브랜치, `save` 저장, `trash` 삭제, `copy` 복사, `download` 다운로드, `upload` 업로드, `refresh-cw` 새로고침, `link` 링크, `search` 검색, `arrow-right-left` 교환, `bug` 버그, `database-backup` 백업, `circuit-board` 회로기판, `memory-stick` 메모리, `webhook` 웹훅, `container` 컨테이너, `git-pull-request` 풀리퀘스트, `git-commit-horizontal` 커밋, `git-merge` 병합, `mouse-pointer-click` 클릭, `wifi-off` 오프라인, `gauge` 성능, `blocks` 모듈 |
> | AI 도구 | 8 | `brain-circuit` 머신러닝, `bot-message-square` 챗봇, `wand-sparkles` 자동생성, `scan-text` 문자인식, `audio-lines` 음성인식, `text-cursor-input` 프롬프트, `image-plus` 이미지생성, `captions` 자막 |
> | 보안 | 19 | `lock` 잠금, `key` 열쇠, `shield-check` 보안, `lock-open` 잠금해제, `shield` 보호, `shield-alert` 위협, `shield-x` 차단, `fingerprint-pattern` 지문, `eye` 보기, `eye-off` 숨김, `scan-face` 얼굴인식, `key-round` 비밀번호, `user-lock` 계정잠금, `cctv` 감시, `file-lock` 기밀, `log-in` 로그인, `log-out` 로그아웃, `siren` 비상, `badge-check` 인증완료 |
> | 소통 | 18 | `message-circle` 메시지, `mail` 메일, `bell` 알림, `send` 보내기, `phone` 전화, `video` 영상, `megaphone` 공지, `messages-square` 대화, `at-sign` 이메일주소, `share-2` 공유, `thumbs-up` 좋아요, `thumbs-down` 싫어요, `heart` 좋아함, `face-slightly-smiling` 만족, `face-slightly-frowning` 불만, `mic` 말하기, `inbox` 받은편지함, `message-square-text` 댓글 |
> | 상태와 경고 | 20 | `info` 정보, `triangle-alert` 경고, `circle-check` 완료, `circle-x` 실패, `check` 확인, `x` 취소, `circle-alert` 주의, `octagon-alert` 위험, `circle-question-mark` 질문, `ban` 금지, `circle-plus` 추가, `circle-minus` 제거, `star` 중요, `flag` 표시, `loader` 진행중, `circle-pause` 일시정지, `circle-play` 시작, `sparkles` 새기능, `trophy` 성공, `rocket` 출시 |
> | 생각과 구조 | 9 | `target` 목표, `list-checks` 체크리스트, `puzzle` 구성요소, `layers` 계층, `workflow` 작업흐름, `split` 나누기, `merge` 합치기, `scale` 공정, `goal` 목표달성 |
>
> **회귀 확인 (explainer 2차, 같은 방식)**: 편집 전 기준값(`Scene` fixture 39개(기존 27 + 설명형 12) + `props.example` + `TitleBullets` ID 4개 = 44개 렌더, 5,610프레임, `tmp/c_check/ex2_base_a`, `ex2_base_b`)은 두 번 렌더해 5610/5610 일치(결정적, 1차 PR 의 기준값과도 5610/5610 일치). 편집 후 44/44 렌더, 5610/5610 프레임이 기준과 일치(`tmp/c_check/ex2_final`). 새 fixture 13개(2,280프레임)를 두 번 렌더해 2280/2280 일치, 전 프레임에서 안전 영역 밖 픽셀 0. 안쪽 여백 최소: 표 행 이름·열 이름 28px, 흐름 상자 테두리 안쪽과 내용 35px, 강조 상자 44px(요구 28). 글자·아이콘 끝과 안전 영역 사이 최소 오른쪽 57px, 아래 99px(요구 40). 선과 테두리는 안전 영역 끝까지 쓸 수 있다(강조 상자 테두리는 x 160~1760, 흐름 4단계 상자는 x 176~1744. 4행 표의 마지막 구분선은 y 876 으로 안전 영역 아래와 64px). 대표 프레임과 비교 시트는 `tmp/c_check/frames/ex2_*`, `ex2_contact_sheet.png`. `Scene.tsx`, `TitleBullets.tsx`, `Root.tsx`는 diff 0줄. `renderer/src`가 바뀌었으므로 **기존 클립 캐시(`clip.fingerprint`)는 첫 실행에서 한 번 무효화되어 모든 씬이 다시 렌더된다** (의도된 동작, 오류 아님).

> **설명형 장면 사이 전환 (옆으로 밀기, 렌더러만, 2026-10-23)**: 씬은 따로 렌더해 `-c copy`로 이어 붙이므로 두 씬을 겹칠 수 없다. 그래서 설명형 5종은 씬 시작에 내용 전체가 오른쪽에서 밀려 들어오고, 씬 끝에 왼쪽으로 밀려 나간다(배경은 흰색 고정, `src/explainer/SlideTransition.tsx`). 나가기 `Easing.in(Easing.sin)`과 들어오기 `Easing.out(Easing.sin)`이 같은 거리(1920px = 화면 폭 하나)·같은 프레임 수(각 18프레임, 0.6초)의 거울 곡선이라, 이어 붙이면 한 캔버스가 `inOut(sin)`으로 계속 왼쪽으로 움직이는 것처럼 보인다(이음매 최고 속도 167px/프레임, 이동량이 7, 22, …, 167, 167, …, 22, 7 로 이어짐). `interpolate`와 Easing만 쓴다.
> - **프레임**: 들어오기는 프레임 `0..16`(`u=(j+1)/18`, 첫 프레임에서 이미 한 칸 들어와 있음), 17부터 제자리. 나가기는 `N−18..N−1`(`u=(k+1)/18`, 마지막 프레임은 완전히 빠진 흰 화면). 이음매에서 같은 위치가 두 번 찍히지 않게 이렇게 잡았다. 이동량이 0 인 프레임에는 `transform`을 아예 넣지 않아 그 사이 프레임은 전환 전과 픽셀까지 같다. 씬이 아주 짧으면 전환 프레임을 `min(18, floor((N−1)/2))`로 줄인다.
> - **끝 페이드 아웃 대신**: 밀려 나갈 때는 `Scene`의 끝 8프레임 페이드 아웃을 그리지 않는다. `Scene.tsx`의 `Layout`에 선택 필드 `fadeOut?: (props) => boolean`을 더했고(`false`면 페이드 생략), 기존 8종은 이 필드가 없어 코드 경로와 출력이 그대로다. `test_templates`가 읽는 `const LAYOUTS` 블록은 바뀌지 않았다.
> - **제목**: 들어오기가 켜져 있으면 제목은 처음부터 보인다(캔버스와 함께 밀려 들어옴, `ExTitle`이 `useSlideIn()`을 읽어 `fadeUp` 시작을 −15 로 당김). 나머지 요소가 나타나는 시각(큐, 예비 시각, 중심 상자 등의 `fadeUp(6)`)은 바꾸지 않았다. 큐가 들어오기 구간(0~16) 안에 있으면 그 요소는 움직이는 캔버스 위에서 나타난다(fixture 의 첫 큐는 30프레임 이상, 실제 음성 10씬의 첫 큐는 35프레임 이상이라 겹치지 않음).
> - **props** (`types.ts`의 `ExplainSlideProps`, 설명형 5종만): `slideIn?: boolean`, `slideOut?: boolean`, 생략하면 둘 다 켬. `slideIn: false`면 제자리에서 시작(전환 전과 같음), `slideOut: false`면 기존 끝 8프레임 페이드 아웃. 둘 다 `false`면 전환 전 렌더와 프레임까지 같다(아래 회귀 확인). 지금 서버는 이 키를 넘기지 않는다(서버 PR, 아래).
> - **씬 끝 여유 (측정)**: 영상 길이 = 음성 길이 + 0.8초(`scene.py`의 `PADDING_SEC`), 프레임 수 `ceil(x 30)`이고, 실제 음성의 "음성 길이"는 마지막 글자 끝 시각이다. 그래서 마지막 글자 뒤 최소 24프레임이 남고 나가기 18프레임은 그 뒤 6프레임에서 시작한다. 실제 음성 10씬(`tmp/real_api`, 10/21)을 무음 검출(−45dB)로 재면 소리는 마지막 글자 시각보다 0.28~0.37초 먼저 끝나서, 목소리가 끝난 뒤 나가기 시작까지 최소 약 14프레임(0.47초)이다. 서버 변경 없이 들어간다. 목소리 뒤에 더 오래 멈추고 싶으면 서버 PR 에서 설명형만 끝 여유를 늘린다(예: 1.0초).
> - **이음매 확인**: `ex_lines_api_3`(210프레임) -> `ex_flow_api_3`(180프레임)를 `lecture.py`와 같은 concat(`duration` 고정, `-c copy`)으로 이은 `tmp/c_check/tr_seam.mp4`(13.0초, 390프레임). 이음매 앞뒤 프레임 시트 `tmp/c_check/frames/tr_seam_sheet.png`, 개별 `tr_seam_f*.png`(PNG 추출 때 앞쪽에서 1프레임이 복제되어(`dup=1`) 파일 번호가 실제 프레임보다 1 크다. mp4 자체는 390프레임). 눈으로 보면 끊김 없이 한 방향으로 가속·감속한다. 앞 씬 글이 x 1304 에서 끝나 프레임 206~209 의 4프레임은 흰 화면이고, 다음 씬 첫 프레임은 오른쪽 끝 8px(x 1912~)만 보인다(내용 폭에 따라 달라짐, 끊김이 아니라 캔버스의 빈 부분). concat 로그의 오디오 `Non-monotonic DTS` 경고는 `lecture.py`와 같은 방식에서 나오는 것으로 영상 프레임 수에는 영향 없음.
>
> **서버 PR 에서 한 것 (2026-10-23)**: 아래 1번(강의 경계를 렌더 전에 정하기)은 하지 않았다. `slideIn`·`slideOut`은 강의가 아니라 **덱 순서**로 정한다(5-2 "설명형 장면"). 2번의 "강의의 첫·마지막 씬은 false"는 "덱의 첫·마지막 씬은 false"로 바뀌었고, 5번(강의를 다시 나누면 경계 씬 재렌더)은 필요 없다. 4번 props 순서는 그대로 따랐다. 6번(표 통합)은 하지 않았다. 아래는 렌더러 PR 때 적은 원래 계획이다.
>
> **서버 PR 에서 할 일 (전환, 렌더러 PR 때 계획)**:
> 1. **강의 경계를 렌더 전에 정하기**: 지금 `run_lecture`는 씬마다 `run_scene`(음성 + 렌더)을 끝낸 뒤 그 길이로 강의를 나눈다(`plan_lectures`). 그래서 렌더할 때 그 씬이 강의의 첫 씬·마지막 씬인지 모른다. 씬 길이는 음성만 만들면 정해지므로(`음성 길이 + 0.8`) 순서를 **모든 씬 음성 -> 강의 나누기 -> 렌더**로 바꾼다. 강의 나누기 결과는 지금과 같아야 한다(같은 길이로 나누므로). 대안(나눈 뒤 경계 씬만 다시 렌더)은 렌더가 두 번 들어 비추천.
> 2. **slideIn·slideOut 을 이웃 씬에 따라 정하기**: 같은 강의 안에서 `slideIn = 앞 씬이 있고 설명형`, `slideOut = 다음 씬이 있고 설명형`. 따라서 강의의 첫 씬은 `slideIn: false`, 마지막 씬은 `slideOut: false`(끝 페이드 아웃), 설명형이 아닌 씬(어두운 `section_title`, `big_statement` 등)과 맞닿는 쪽도 `false`. 설명형이 아닌 템플릿은 이 키를 받지 않는다(props 에 넣지 않음).
> 3. **이유 (분석)**: 설명형 -> 어두운 `section_title`은 내용이 왼쪽으로 빠진 흰 화면에서 바로 어두운 화면으로 컷되어 "계속 움직일 것 같다가 끊긴다". `section_title` -> 설명형은 어두운 페이드 끝에서 흰 화면으로 컷된 뒤 밀려 들어오는데, 이것은 전환 전에도 있던 어두운/흰 컷(알려진 한계)이고 첫 프레임이 거의 빈 흰 화면이라 덜 거칠다. 그래도 움직임이 이어지지 않는 쪽에는 미는 동작을 쓰지 않는다는 한 가지 규칙으로 정리한다. 어두운/흰 컷 자체는 별도 과제.
> 4. **props 순서와 캐시**: 두 키는 설명형 props 에서 `durationInSeconds` 다음에 둔다(fixture 와 같은 순서). 키가 props 에 들어가므로 렌더 캐시 지문(`props.json`)이 경계 씬마다 달라진다(의도된 동작). 대본·TTS 캐시와는 무관하다.
> 5. **강의를 다시 나누면 경계 씬 재렌더**: 부분 수정(F8) 등으로 강의 경계가 바뀌면 새 첫·끝 씬과 이웃이 바뀐 씬의 `slideIn`·`slideOut`이 바뀌므로 그 씬들만 다시 렌더한다(규칙 9 "재렌더링 없이 재조립"의 예외로 기록).
> 6. 설명형 템플릿을 `TEMPLATES`·`RENDERABLE`에 넣고 `EXPLAINER_LAYOUTS`를 `LAYOUTS`로 합칠 때 `fadeOut` 필드와 `SlideTransition` 감싸기를 그대로 옮긴다.
>
> **회귀 확인 (전환, 같은 방식)**: 편집 전 기준값(기존 32개 렌더(`Scene` fixture 27 + `props.example` + `TitleBullets` ID 4) + 설명형 fixture 25개 = 57개 렌더, 7,890프레임, `tmp/c_check/tr_base_a`, `tr_base_b`)은 두 번 렌더해 7890/7890 일치(결정적, 기존 32개는 explainer 2차 기준 `ex2_base_a`와도 3420/3420 일치). 편집 후(`tmp/c_check/tr_after`) 기존 32개는 3420/3420 일치. 설명형 25개는 모두 프레임 `0..16`과 `N−18..N−2`만 바뀌었고(렌더마다 34프레임, 합계 850프레임) 그 사이 `17..N−19`는 전부 일치한다. `N−1`은 전환 전(페이드 완료)과 후(완전히 빠짐) 모두 흰 화면이라 같다. 새 fixture: `ex_flow_api_3_noslide`(둘 다 false)는 기준 `ex_flow_api_3`과 180/180 일치, `ex_lines_api_3_inonly`(`slideOut: false`)는 기준 `ex_lines_api_3`과 `0..16`의 17프레임만 다르다(193/210). 이동이 끝난 첫 프레임(17)과 나가기 직전 프레임(`N−19`)에서 안전 영역 밖 흰색 아닌 픽셀 0(27/27, `tr_after/_safe.txt`, 대표 프레임 `frames/tr_sc_ex_*`). 이동 중 프레임은 안전 영역 밖에 내용이 걸친다(의도). 편집 후 렌더는 한 번만 했다(결정성은 기준값 두 번으로 확인).
>
> **렌더 규칙 (이 서버, 계정 메모리 상한 `memory.high` 5 GiB, `memory.max` 8 GiB)**: Remotion 렌더는 한 번에 하나, `--concurrency=2`, `nice -n 15 ionice -c3`. 시작 전 load ≤ 16 이고 계정 메모리(`memory.current`) ≤ 3.5 GiB 가 될 때까지 기다린다(실측 렌더 중 약 2.3 GiB). 프레임 PNG 는 `/dev/shm`에 쓰고 해시만 남긴 뒤 바로 지운다. 진행은 `tmp/c_check/tr_progress.txt`에 렌더마다 한 줄 남겨 중단돼도 이어서 돌린다. typecheck 와 pytest 는 동시에 돌리지 않는다. `TitleBullets.tsx`, `Root.tsx`, `layouts/`는 diff 0줄. `renderer/src`가 바뀌었으므로 **기존 클립 캐시(`clip.fingerprint`)는 첫 실행에서 한 번 무효화되어 모든 씬이 다시 렌더된다** (의도된 동작, 오류 아님).

#### 렌더러 변경 PR 체크리스트 (클립 캐시 지문, 2026-11-14)

클립 캐시 지문은 `renderer/src` 전체 해시가 아니라 **`renderer/RENDER_EPOCH`**(`src` 밖의 정수 한 줄)와 props·음성·그림으로 만든다(`pipeline/lecture.py`의 `clip_fingerprint`). 그래서 위 회귀 기록의 "`renderer/src`가 바뀌어 클립 캐시가 한 번 무효화된다"는 문장은 이 날짜 이후 적용되지 않는다.

- 기존 템플릿의 **모습이 바뀌면** `RENDER_EPOCH`를 +1 한다. 올리면 기존 작업은 첫 수정 때 **전 장면이 다시 렌더**된다(장면당 약 20~30초).
- **새 템플릿만 추가**하고 기존 템플릿의 프레임이 그대로면 올리지 않는다. 기존 작업의 클립이 유지된다.
- 새 요소가 props 에 들어가는 변경은 props.json 이 달라지는 장면의 지문만 바뀐다(epoch 와 무관).
- 올릴지 말지는 **프레임 해시 회귀 확인**(위 방식, 편집 전후 기준 프레임 비교)으로 정한다: 기존 fixture 의 프레임이 하나라도 바뀌면 올린다. 올리는 것을 깜빡하면 옛 모습의 클립이 남는다.
- 전환: epoch 가 1 일 때에 한해, 저장된 지문이 "지금 `renderer/src` 기준 옛 방식 지문"이면 맞는 것으로 보고 새 지문으로 고쳐 쓴다(`fingerprint_matches`). 옛 지문이 아직 남아 있는 클립은 `renderer/src`가 바뀌기 전에 한 번 열어 두어야(수정·다시 만들기) 새 지문이 된다. epoch 가 2 이상이면 옛 지문은 받지 않는다.
- epoch 는 **모든 배치 버전 공용**이다. 올리면 v1~v3 작업도 첫 수정 때 전 장면이 다시 렌더된다(모습은 같고 시간만 든다).
- **병합 직전에 다시 맞춘다**: 두 PR 이 각각 같은 값(예: 2 → 3)으로 올리면 git 은 충돌 없이 합쳐 두 번째 PR 의 무효화가 사라진다. 병합 직전에 브랜치를 main 에 맞추고 `RENDER_EPOCH = main 값 + 1` 인지 확인한다.
- **되돌릴 때도 +1**: 모습을 바꾼 PR 을 revert 해도 epoch 는 내리지 않고 main 값 + 1 로 둔다 (내리면 뒤 PR 과 충돌하거나 다른 모습의 클립과 지문이 겹칠 수 있다).
- 기록: 1 → 2 (2026-12-04, `chore/seonho-v4-epoch-docs`) PR #285 가 v4 모습(표·방사형의 v4 전환, 3항목 목록·단계 흐름 변주, 아이콘)을 바꾸고 올리지 않은 것을 보정.
- 기록: 2 → 3 (2026-12-04, `fix/seonho-v4-no-invented-text`) v4 화면에서 원문에 없는 글("n가지 구성", "n가지 핵심 내용", "강의 개요", "핵심 안내", 표지 "EduStudio")을 뺌.
- 기록: 3 → 4 (2026-12-04, `fix/seonho-v4-chip-font`) 칩이 없어도 제목 위치 고정, 글자 크기(본문 28·라벨 24 이상), 가로 단계 카드 위쪽 정렬, 세로 단계 4개 제목 34.
- 기록: 4 → 5 (2026-12-04, `feat/seonho-v4-text-budget`) v4 글 한도: 넘치는 글은 글자를 한 단계씩 줄인다 (기존 fixture 화면은 그대로, 넘치던 옛 장면만 바뀐다).
- 기록: 5 → 6 (2026-12-04, `fix/seonho-v4-color-theme`) blur 광원 제거, Callout 밝은 바탕 + 강조색 카드, fanout 왼쪽 패널·list_red 바탕 단색 + 얇은 강조선, 표지 원 테마색 단색, 진행선 단색, 색 토큰.
- 기록: 6 → 7 (2026-12-04, `feat/seonho-v4-warn`) warn 되살리기: 경고 Callout 빨강 카드, 항목·단계·갈래의 ⚠ 표시, 표 경고 행 빨간 엑스. warn 이면 list_red 로 바꾸던 adapter 규칙 제거.
- 기록: 7 → 8 (2026-12-04, `feat/seonho-v4-motion-appear`) 장면 안 움직임: 자리표시 → 말하는 시각에 글, 진행선·갈래선이 그 항목까지, Callout 문장이 말할 때 진해짐, 등장이 끝나면 transform 제거.
- 기록: 8 → 9 (2026-12-22, `feat/chanmin-template-design`) v4 모습 다시 그림: 머리(라벨 글 + Bold 제목, `v4TitleStep`), 강조 카드 그라데이션 → 단색, 정리·표·막대·숫자를 흰 패널 하나 안의 칸으로, 막대 이름은 처음부터·숫자는 말할 때, 도넛 오른쪽·목록 왼쪽, 갈래 위 카드 가운데 아이콘, 갈래 왼쪽 칩 → 흰 Bold 라벨, 표지 원 장식 옅게. 같은 9 안에서(병합 전) 생동감·색 추가: 줄 형태 강조 띠 이동, 카드 1.02배, 체크 그리기, 아이콘 0.9 → 1배, 표지 점 회전, 보조색 accent.end.

#### 배치 버전 4 (v4 벤토, `renderer/src/v4/`, 2026-12-22 기준)

- **누가 쓰나**: 서버 기본값 `LAYOUT_VERSION_DOC = LAYOUT_VERSION_PPT = 4` (`server/media/templates.py`). 서버는 **설명형 7종과 표지(`section_title`)에만** `props.layoutVersion` 을 넣는다(`pipeline/scene.py`). 그 밖의 템플릿(PPT 흐름의 `image_focus`·`slide_image`, 설명형으로 바꾸지 못한 옛 템플릿)은 v1 배치로 그려진다.
- **경로**: `Scene.tsx` → `isV4Scene` 이면 `v4/layout.tsx` 의 `V4_LAYOUT`. props 에 `v4` 키가 있으면 그대로(시연 fixture `renderer/fixtures/demo_v4_*.json`), 없으면 `v4/adapter.ts` 의 `adaptToV4` 가 서버 props 를 v4 모양으로 바꾼다. `adaptToV4` 가 null 이면 v3 설명형으로 대신 그린다(서버 데이터로는 지금 일어나지 않는다).
- **모양 14종** (`V4Kind`): `cover`, `list_red`, `columns`, `bento`, `big_numbers`, `bar_chart`, `donut_chart`, `line_chart`, `callout`, `timeline`(가로·세로), `compare`, `label_rows`, `fanout`(left·top), `table`.
- **adapter 변환표**:

| 서버 템플릿 | v4 모양 |
|---|---|
| `section_title` | `cover` (label 은 부제) |
| `explain_lines` | 1개 `columns` · 수치 합계 100% `donut_chart` · 시기별 수치 3~4개 `line_chart`(아래 꺾은선 규칙) · 수치 2~4개 같은 단위 `bar_chart`, 다른 단위 2~3개 `big_numbers` · 2개·preview `list_red` · 3개는 섹션 번호 % 3 에 따라 `columns`/`bento`/`list_red` · 4개 `bento` |
| `explain_table` | 수치 합계 100% `donut_chart` · 행 이름이 시기인 수치 `line_chart` · 2열 같은 단위 수치 `bar_chart`, 그 밖 `table` |
| `explain_fanout` | label 있고 (짝수 섹션 또는 항목 3개 이상) `fanout` top, 그 밖 left |
| `explain_flow` | 짝수 섹션 `timeline` 세로, 그 밖 가로 |
| `explain_contrast` | `compare` (칸 라벨 짝으로 change/right_wrong/parallel) |
| `explain_callout` | `callout` |
| `explain_checklist` | `label_rows` |

- 섹션 번호는 label(`"02 · 이름"`)의 첫 숫자다. 문서 흐름의 도입·정리 장면과 PPT 흐름의 본문은 label 이 없어 0 이다.
- **색**: 색 값은 `src/v4/tokens.ts` 에만 둔다(강조색은 `resolveV4Accent(theme)`). 넓은 면(전면 바탕·패널·Callout 카드)은 단색 + 얇은 강조선(`V4.edge`), blur 광원·전면 그라데이션은 쓰지 않는다 — 인코딩한 mp4(x264) 프레임에서 blur 광원 자리에 동심원 계단 무늬, 전면 그라데이션에 사선 띠가 보였다(2026-12-04). 강조 카드도 단색 `accent.main` 이다(2026-12-22, 예전 `cardGradient`·`bgGradient` 토큰 삭제, `check-v4-adapter.mjs` 가 `cardGradient(`·`linear-gradient` 를 막는다). 흐린 글은 흰 바탕 위 `V4.sub`(4.76:1), 회색 바탕(`V4.bg`) 위에 바로 놓인 글은 더 진한 `V4.subOnBg`(#566476, 바탕 5.44:1·tint 5.15:1 이상). 강조 카드 위 흰 글은 테마 5종 모두 5.18:1 이상, 강조색 위 보조 글(라벨·설명·단위)은 `V4.onAccentSub`(흰 94%, 4.76:1 이상 — 85% 는 teal 4.42·orange 4.17 이라 바꿨다), 표의 엑스·줄표는 `V4.onAccentMark`(흰 75%, 그래픽 3:1 이상). 보조색은 테마 안의 밝은 색 `accent.end` 만 쓴다(새 계열 색 없음): 막대(강조 띠 밖, end 를 흰색에 40% 섞은 `barSoftOf` — 강조 줄보다 덜 눈에 띄게), 진행선·말한 갈래선, 표지 원판·궤도·작은 점, 아이콘 바탕 `iconBgOf(accent)`(end 를 흰색에 20% 섞은 단색, tint 보다 조금 진하고 아이콘 선 main 대비 3:1 이상). `accent.end` 는 흰 바탕 글자 대비가 낮아(navy 3.68, teal 약 2.5) 글자에는 쓰지 않는다. 카드 번호(01, 02)는 강조색 Regular(예전 Light), 큰 숫자(big_numbers)의 강조되지 않은 숫자는 강조색. `check-v4-adapter.mjs` 21·22번이 대비를 계산해 확인한다.
- **글자 크기**: 본문 최소 `V4.minBody`(28), 라벨(칩·STEP·CHECK·번호·꼬리표)은 토큰 `V4.labelText`(24)·`V4.chipText`(26)만 쓴다. `check-v4-adapter.mjs` 가 `fontSize` 값 자리의 숫자가 28 이상인지 확인한다.
- **머리(제목)** (`common.tsx` 의 `V4Header`, 2026-12-22): 위에서 `V4.headerTop`(92)에 라벨 글(칩 자리, 32 Bold 강조색, 칩이 없으면 빈 줄로 높이 유지) → `V4.headerGap`(16) → 제목(Bold). 제목 크기는 `v4TitleStep`(`textBudget.ts`, 서버 `v4_title_step`, 사례 `v4_title_*`): 한 줄에 들어가면 92/112, 아니면 두 줄 안에 드는 80/96 → 72 → 64. 두 줄 제목도 본문(`contentTop` 380)과 24px 이상 띄운다. 본문 영역 `contentTop` 380 ~ `contentBottom` 880 은 그대로.
- **모습** (2026-12-22): 바탕 `V4.bg` 회색 위 흰 패널·카드. 정리(label_rows)·표·막대·숫자(big_numbers)는 흰 패널(`V4Panel`) 하나 안에 칸을 두고, 강조된 칸은 패널 가장자리에서 `V4.panelInset`(8) 안쪽에 강조색 단색(`V4Cell`). 아직 말하지 않은 칸은 옅은 테두리 자리표시.
  - big_numbers: 3개 이상이면 왼쪽 큰 칸(첫 숫자, 짧으면 320까지 크게) + 오른쪽 줄. 오른쪽 설명 글은 44 → 40 → 36 → 32 단계, 굵기는 Medium 하나(강조 띠 안·밖 글자가 같은 자리에 놓여야 해서 강조 때 Bold 로 바꾸지 않는다). 단위 글은 32 이상. 숫자는 강조 전 강조색, 띠 안에서는 흰색.
  - bar_chart: 막대 이름은 처음부터, 숫자는 그 막대를 말할 때 나타나 센다(그 전에는 "0" 같은 값을 보이지 않는다). 강조된 줄은 강조색 단색 띠 + 흰 이름·막대·숫자(띠 밖 막대는 옅은 `barSoftOf(accent)`, 이름은 늘 Bold). 4줄 이상이면 판 위아래 여백을 12로 줄여 줄 높이를 확보하고, 띠를 줄 안쪽 3px에 둬서 글과 띠 가장자리를 위아래 10px 이상 띄운다(3줄 이하는 여백 48·띠 4px 그대로).
  - table: 열 이름 위 여백 3행 이하 24·4행 이상 20, 열 이름 줄 36 + 간격 10. 행 높이는 `v4TableStep` 식 그대로(글 한도 같음)이고 화면의 행 사이 간격만 3행 이하 18·4행 이상 12 (4행 판 490, 3행 498 ≤ 500). 행 이름 Bold·칸 글 Medium 은 강조와 상관없이 같다. 행 자리표시는 옆으로 움직이지 않고 제자리에서 서서히 나타난다(예전 왼쪽에서 들어오며 테두리가 판 밖으로 나갔다).
  - label_rows: 왼쪽 라벨 글은 한 화면에서 모두 같은 크기로, 모든 라벨이 라벨 칸 한 줄에 드는 가장 큰 크기 36 → 32 → 28(최소 28). 라벨 칸 폭(260/300)은 그대로라 본문 글 한도와 무관.
  - donut: 목록 왼쪽·도넛 오른쪽. 강조된 조각만 바깥으로 두꺼워진다. 가운데 글·목록 동작은 예전 그대로(첫 큐 전에는 합계, 뒤에는 그 조각의 이름 + 값, 이름이 두 줄을 넘으면 값만). 목록 강조는 강조색 띠 + 흰 글자(범례 점은 흰 테두리), 띠 자리를 정하려고 줄 높이를 모두 같게(가장 높은 줄 기준, 이름 줄 수는 `estimateLines`, 값 칸 폭은 `boldEm`).
  - line_chart (꺾은선, 2026-12-22, `LineChart.tsx` + 배치 `lineLayout.ts`): 머리글 아래 흰 판(y 380~880) 하나. 세로축은 0부터, 숫자 축 없이 옅은 가로줄만, 시기 이름(알약 자리)은 처음부터 보인다. 말하는 항목은 강조색 알약(`bandAt` 띠, 앞 시기에서 미끄러짐) + 큰 점·둘레 원(tint) + 아래로 점선 + 큰 숫자(강조색), 지나간 항목은 작은 흰 점(선 색 테두리) + 작은 숫자(본문색), 아직 말하지 않은 점·선·숫자는 보이지 않는다. 선 아래 면은 tint 단색. 숫자는 모든 항목이 같은 크기(말하는 항목 96~56, 지나간 항목 48~32, 칸 폭 - 24 안에 드는 가장 큰 크기)이고 점 위에, 앞뒤 선이 숫자 칸 양 끝을 지나면 그보다 위에 둔다. 정수 부분 4자리 이상은 천 단위 쉼표를 더한다(이 모양만, `lineNum`, 값·원문 쉼표·소수는 그대로). 공통 대상 글(예: "1분기 문의 12건"의 "문의", 표는 같은 설명 칸)이 제목·라벨에 없으면 판 왼쪽 위에 32 Bold `V4.sub` 로 쓰고 그만큼 그래프 높이를 줄인다(가장 큰 값 자리 150 → 210). 선 색 `V4_LINE`(lg_red·burgundy·navy 는 `accent.end`, teal·orange 는 `accent.bgEnd`, 흰 판·tint 위 3:1 이상). 항목에 `data-slot` 이 없고 warn 표시도 하지 않는다(막대·도넛과 같다). `check-v4-adapter.mjs` 23번이 720가지 값 모양(오르내림·꺾임·급경사·0·긴 숫자·소수·대상 글)에서 숫자끼리·숫자와 선·점·판 가장자리가 겹치지 않는지 계산한다. 새 모양이라 기존 화면은 그대로여서 `RENDER_EPOCH` 는 올리지 않았다(기존 fixture 6개 990프레임 해시 동일). 저장된 `v4Shape` 가 없는 옛 장면은 다시 렌더될 때만 꺾은선으로 바뀐다.
  - 꺾은선 규칙 (서버 `media/v4_shape.py` `_period_point`·`_period_series`·`_table_period_series` = adapter `extractPeriodPoint`·`extractPeriodSeries`·`extractTablePeriodSeries`, 사례 `shared/v4_shape_cases.json` 의 `line_*`·`table_line_*`·`not_line_*`): 항목 3~4개가 모두 시기로 시작하고(`N년`·`N년도`·`N분기`·`N월`·`N주차`·`N일차`·`N회차`, 시기 바로 뒤에 숫자가 붙으면 시기가 아니다 — "1분기12건"은 아님, "1분기 12건"은 맞음), 나머지 글에 숫자가 정확히 하나이고 그 바로 뒤에 단위가 있을 때. 시기 종류·단위·대상 글(조사 에·에는·은·는·의 등을 뗀 나머지)이 모두 같고, 시기 번호 간격이 일정하게 늘고, 값이 두 가지 이상이어야 한다. 단위가 `단계` 이거나, 시기가 월인데 단위가 `일`·`주`(날짜: "1월 10일")이면 아니다. 숫자 앞에 붙은 부호(-·+·▲·▼)도 아니다. 표는 행 이름이 시기이고 값 칸 앞 설명 칸이 모든 행에서 같을(또는 비었을) 때. 도넛 조건이 먼저이고(합계 100%면 도넛), 꺾은선이 되면 후보 맨 앞에 `line_chart`, 그 뒤는 예전 후보 그대로라 꺾은선 전에 저장된 막대·카드·표는 그대로 그린다. 예전 수치 읽기(`METRIC_RE`·`extractMetric`)는 바꾸지 않았다.
  - fanout top: 가운데 알약 모양 중심 글 → 갈래선 → 카드(가운데 원 아이콘 + 글). 알약 바탕은 표지 큰 원과 같은 세기(accent.end 0.13), 글자는 `V4.text`(강조색 글자는 teal·orange 에서 4.5:1 미만이라). 한 화면의 카드는 글자 크기가 모두 같고(9자 이상 글이 하나라도 있으면 `v4FanoutStep` 크기, 모두 짧으면 52), 가장 줄이 많은 카드 기준으로 묶음 높이를 정해 아이콘·글 첫 줄 위치가 같다. fanout left: 왼쪽 패널의 칩을 흰 Bold 라벨 글로(배치는 그대로).
  - cover: 제목 Bold, 오른쪽 원 장식(`accent.end` 옅은 원판 + 궤도선 + 점 두 개)은 제목이 길면 오른쪽에 붙은 채 줄어 제목과 48px 이상 띄운다(`decoScale`). 브랜드 줄은 그대로.
  - 숫자·영문 Bold 폭: Pretendard Bold 의 숫자는 Medium 보다 넓다(숫자 0.66em, %·W 0.96~1em). 큰 숫자는 `src/v4/fit.ts` 의 `fitNumber`(Bold 폭으로 칸에 맞는 가장 큰 크기, 같은 줄끼리는 `fitNumbersSame`)로 고른다.
- **글 한도** (`renderer/src/explainer/textBudget.ts` 의 `v4*Step`, `server/media/text_budget.py` 의 `v4_*_step`, 같은 사례 `shared/explainer_text_budget_cases.json` 의 `v4_*`): 모양마다 글 칸 폭·높이 안에 들어가는 가장 큰 글자 단계를 고른다. 첫 단계는 지금 크기라 한도 안의 글은 화면이 그대로이고, 넘치면 한 단계씩 줄인다(본문 최소 28). 가장 작은 단계에서도 넘치면 `ok: false`이고 자르지 않고 그린다. 서버 계약(v3 한도)은 바꾸지 않았다(넘침 경고 `v4_text_over`·수정 화면 안내는 다음 PR). 폭·높이 값은 `src/v4/*.tsx` 배치와 같아야 하며, 배치를 바꾸는 PR 은 이 값과 사례를 같이 고친다. `check-v4-adapter.mjs` 가 `v4_adapter` 샘플(서버 계약 통과)이 모두 v4 칸에 들어가는지 확인한다.
- **원문에 없는 글 금지**: v4 컴포넌트·adapter 는 기본 글을 지어내지 않는다 (칩은 label·badge 가 있을 때만). 남기는 것은 번호 라벨(`STEP 01`, `CHECK 01`, `01`)과 비교 꼬리표. `check-v4-adapter.mjs` 가 금지 글과 샘플의 화면 글 출처를 확인한다.
- **모양 정하기 (서버, `server/media/v4_shape.py`)**: 배치 버전 4 의 설명형·표지 장면마다 scenes.json 선택 키 `v4_shape` = `{"kind", "variant"?}` 를 서버가 정해 props `v4Shape` 로 넘긴다. 후보(`candidates`)의 첫 모양은 adapter 규칙과 같고(공용 사례 `shared/v4_shape_cases.json` 을 `tests/test_v4_shape.py`·`check-v4-adapter.mjs` 가 같이 확인), 덱 순서로 앞 장면과 **같은 생김새 그룹**이 이어지지 않게(먼저), 그다음 같은 모양(kind + variant)이 이어지지 않게 비용(후보 순서 + 같은 그룹 10000 + 같은 모양 100)이 가장 작은 조합을 고른다(결정적, 같으면 앞 장면부터 앞 후보). 생김새 그룹(`SHAPE_GROUP`, 이 파일 한 곳): 줄 목록형 = table·label_rows·timeline(vertical)·list_red·fanout(left), 카드 나란히형 = columns·bento·timeline(horizontal)·fanout(top)·big_numbers·compare, 가운데 강조형 = callout, 그래프형 = bar_chart·donut_chart·line_chart, 표지 cover 는 그룹 규칙 제외. 피할 수 없으면 plan.json 경고만: 같은 모양 `v4_shape_repeat`, 모양은 다르고 그룹이 같으면 `v4_group_repeat`(사례: `shared/v4_shape_cases.json` 의 `group_cases`). 문서 흐름은 `balance_templates` 뒤, PPT 흐름은 layout_version 을 넣은 뒤. 장면 하나의 화면 글을 고쳐 저장된 모양을 더 그릴 수 없을 때만 그 장면만 다시 고른다(`refit_shape`, 이웃 고정, 이웃과 다른 그룹을 먼저) — 다른 장면의 props 는 그대로라 캐시가 맞는다. 렌더러는 `v4Shape` 가 그 장면에 그릴 수 있는 모양일 때만 쓰고 틀린 값·없는 값은 무시한다(옛 작업·되돌리기 대비). 키가 없는 옛 작업은 props 가 예전과 같아 EPOCH 와 무관.
- **경고(warn)**: 서버 `tones[i] = "warn"`(explain_lines·fanout·flow·table)·`tone = "warn"`(explain_callout)을 그대로 쓴다. 경고 빨강 `V4.warn`(#C81E1E, v3 와 같은 값). Callout 은 빨강 카드 + ⚠ 칩, columns·bento·list_red 는 번호 자리(또는 옆)에, fanout·timeline 은 아이콘 칸에 ⚠ 표시(`common.tsx` 의 `WarnMark`: 빨간 칸 + 흰 테두리 — 빨강 계열 강조색 위에서도 보인다), 표는 그 행의 엑스가 빨강. warn 이 있어도 모양은 바꾸지 않는다. 경고 표시는 기존 번호·아이콘 칸에 넣어 글 칸 폭은 같다.
- **움직임** (`src/v4/motion.ts` 한 파일, 프레임·큐로만): 카드·행·단계 칸은 처음에 옅은 자리표시로 차례로(예전 등장 시각 10 + 6i), 글은 그 항목의 큐 `e{i+1}` 첫 시각에 나타난다(`appearStarts`, `revealAt`). 큐가 없거나 틀리면 예전처럼 처음에 차례로, `preview`(목차 미리 보기)도 처음에 차례로. 큐로 정한 항목은 앞 항목과 8프레임 이상 띄우고, 장면 끝 직전 큐는 끝 30프레임 전으로 당긴다. 진행선(timeline)·갈래선(fanout top)은 그 항목이 나타날 때 그 항목까지 그려진다(`lineReach`). Callout 문장은 말하기 전에는 옅게. 막대·숫자 카운트는 그 항목을 말할 때(막대 이름은 처음부터 보이고 숫자는 말할 때 나타난다, 2026-12-22). 강조 시작 시각(`cueState`, 9프레임)은 그대로. 등장이 끝나면 transform 을 뺀다(쓸모없는 합성 층 정리). 세로 단계 원 왼쪽 가장자리(x 133~136)가 같은 프레임을 여러 번 렌더하면 가끔 1~7 값이 다른 현상은 원래 있던 것으로 원인 미확인(transform 제거로는 그대로). 렌더 시간은 같은 10초 장면에서 차이 1% 안(2026-12-04 측정). `check-v4-adapter.mjs` 가 규칙을 시험한다.
  - 강조 모습 (2026-12-22, 크기·속도는 모두 `MOTION` 에, 밑줄·반짝임·튕김 없음):
    - 줄 형태(label_rows·table·bar_chart·donut 목록·big_numbers): 강조색 띠 하나(`bandAt`, `common.tsx` 의 `useBand`·`V4Band`)가 큐 프레임에 움직이기 시작해 앞 줄에서 다음 줄로 미끄러진다(거리에 따라 10~14프레임, easeOutCubic). 첫 강조는 제자리에서 왼쪽부터 펼쳐진다(9프레임). 이동 중 다음 큐가 오면 지금 자리에서 이어서 가고(건너뛰기·뒤로 가기 같은 식), 같은 항목이 다시 오면 머문다. 큐가 없으면 띠도 없다. big_numbers 는 오른쪽 줄끼리만 미끄러지고, 왼쪽 큰 칸 ↔ 오른쪽 칸(2개면 두 큰 칸 사이)은 가로질러 날지 않는다: 앞 띠는 제자리에서 오른쪽으로 접히며 사라지고 새 칸의 띠는 제자리에서 왼쪽부터 펼쳐진다(동시에 11프레임, `bandsAt` 의 칸 묶음). 글자는 투명도로 섞지 않고, 바탕 글(본문색) 위에 띠를 그리고 띠가 덮은 곳에만 같은 배치의 흰 글자 사본을 보인다(사본은 `data-slot` 없음) — 이동 중 어느 프레임에도 흰 바탕 위 본문색이거나 강조색 위 흰색이다. 그래서 줄 안 글자 굵기는 강조와 상관없이 하나다.
    - 카드 형태(columns·bento·timeline 과 단계 원·fanout·compare): 강조색을 섞어 흐리게 바꾸지 않고, 큐 프레임에 카드 안에서 왼쪽부터 채워지고(11프레임) 앞 카드는 같은 프레임에 왼쪽부터 빠진다(`fillAt`, `V4Card` 의 `fill` 과 children 함수). 채워진 구간에만 강조색 + 흰 글자 사본이 보여 어느 프레임에도 글자가 읽힌다. 그래서 카드 안 글자 굵기도 강조와 상관없이 하나(columns·bento·compare 본문 Medium). 강조된 카드는 떠오르며(6px) 1.02배(`cardScale`, 한쪽으로 커지는 폭 10px 이하 — 넓은 카드는 덜 커진다). 가장 좁은 카드 사이 22px 안에서 겹치지 않는다.
    - 꺾은선: 그 항목을 말하는 시각(`appearStarts`)에 앞 점에서 그 점까지 선이 이어지고(8프레임, easeOutCubic, 아래 면도 선 끝까지), 선이 점에 닿는 프레임에 점과 숫자가 함께 나타나(6프레임) 숫자가 0부터 센다(12프레임). 첫 점은 바로 나타난다. 앞 선이 아직 닿지 않았으면 닿은 뒤에 시작하고, 장면 끝(밀려 나가기 전)까지 세기가 끝나도록 선 그리기를 줄인다(`lineTimes`·`lineDrawAt`·`lineDotAt`·`lineCountAt`). 큐 간격이 8프레임 이상이면 선·점·숫자 세기가 항목 시작부터 20프레임 안에 끝난다.
    - 체크 표: 그 행이 나타날 때 체크·엑스가 왼쪽 칸부터 선으로 그려진다(`checkDrawAt`, 한 칸 8프레임, 칸 사이 4프레임, 한 행 20프레임 이내. `V4Icon` 의 `draw`).
    - 아이콘(fanout·timeline·compare): 그 항목 글이 나타날 때 0.9배에서 1배로(12프레임, `iconInScale`).
    - 표지: 궤도 위 작은 원 2개가 장면 내내 시계 반대 방향으로 초당 2.5도(50도까지 일정, 그 뒤 70도에 천천히 다가감, `orbitSweep`). 큰 점은 큰 원 왼쪽 끝보다 오른쪽, 작은 점은 자막 띠 위에 머문다(`check-v4-adapter.mjs` 22번).
- **아직 v4 에서 쓰지 않는 서버 필드** (개선 계획 진행 중): `marks`(밑줄), `icons`(adapter 가 글로 다시 고른다), `placement`(화면 배치).
- **PPT 내보내기**(`pipeline/scenes_to_pptx.py`)는 `layout_version` 을 보지 않는다 (v1~v3 설명형 배치를 따른다).
- **변경 규칙**: v4 는 새 배치 버전을 만들지 않고 v4 안에서 고친다(되돌리기는 PR 단위 revert). 모습이 바뀌면 위 체크리스트대로 `RENDER_EPOCH` +1.
- **확인**: `node renderer/scripts/check-v4-adapter.mjs` (루트 `npm test` 에 포함). 모양별 확인 입력은 `renderer/fixtures/demo_v4_*.json`(v4 키 직접 지정)과 `renderer/fixtures/v4_adapter/*.json`(서버 props 모양, adapter 경유).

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

### 11-1. ElevenLabs TTS (공식 문서 확인 2026-10-17, `server/providers/tts/elevenlabs.py`)

- 엔드포인트: `POST https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/with-timestamps`
- 인증: 헤더 `xi-api-key`. 키는 환경변수 `ELEVENLABS_API_KEY` 또는 저장소 루트 `.env` (`Settings.elevenlabs_api_key`, `SecretStr`). 환경변수가 우선.
- 쿼리: `output_format` (기본 `mp3_44100_128`, 형식 `코덱_샘플레이트_비트레이트`. 일부 고음질 형식은 유료 티어)
- 본문(JSON): `text`(필수), `model_id`(기본 `eleven_multilingual_v2`), `voice_settings`(`stability`, `similarity_boost`, `style`, `speed`, `use_speaker_boost`), `seed`, `apply_text_normalization`(`auto`/`on`/`off`) 등
- 응답: `audio_base64`, `alignment`, `normalized_alignment`. 둘 다 `characters`, `character_start_times_seconds`, `character_end_times_seconds`를 가지며 null일 수 있음.
  - **원문 기준 `alignment`만 사용.** null이면 `char_timestamps=None`(큐 없이 렌더). `normalized_alignment`는 글자 수가 달라질 수 있어 쓰지 않는다.
  - 글자 수가 보낸 텍스트와 다르면 `compute_cues`가 큐를 만들지 않는다 (5장). `server/scripts/try_tts.py`로 실제 응답에서 확인.
- 요금(API, 1K자당 USD): `eleven_multilingual_v2` 0.08, `eleven_v3` 0.08, `eleven_flash_v2_5` 0.04. 모델 ID와의 대응은 상품명으로 짝지은 것이라 문서에 명시되지 않음. 비용은 항상 **추정**.
- 모델별 글자 수 제한은 확인한 페이지에 없음 → 우리 쪽 상한만 적용.
- 안전장치: `PROVIDER_MODE=real`에서만 factory가 ElevenLabsTTS를 줌 / 한 번 호출 상한 `TTS_MAX_CHARS`(기본 500, 초과 시 호출 없이 `TTSLimitError`) / 디스크 캐시 `tmp/tts_cache/`(키 = 텍스트+보이스+모델+설정+출력형식) / 호출마다 `tmp/cost_log.jsonl` 한 줄 (`ts, provider, chars, cached, status, cost_usd_estimate, estimated=true`; 텍스트·키는 기록 안 함)
- 수동 확인: `server/.venv/bin/python server/scripts/try_tts.py "텍스트"` (실제 1회 호출)
- **쉼과 속도 (확인 2026-10-24, `best-practices/prompting/controls`, `convert-with-timestamps`)**: `<break time="x.xs" />`는 3초까지, eleven_v3·v4는 지원하지 않고, 너무 많으면 불안정할 수 있다. 대신 줄표(-, --)는 짧은 쉼, 줄임표(...)는 머뭇거림(덜 일정함). 표준 구두점이 자연스러운 리듬을 준다. 쉼표, 마침표, 문장 길이에 대한 구체적 지침은 없다. `previous_text`·`next_text`는 "여러 생성을 이어 붙일 때 이어짐을 좋게" 하는 필드(과금 여부는 문서에 없음). speed는 기본 1.0, 0.7~1.2, "끝값은 품질에 영향을 줄 수 있다". stability 기본 0.5(높으면 단조로울 수 있음), similarity_boost 0.75, style 0(0이 아니면 지연 증가). 쉼 실험은 5-2 끝에 기록.
- **대본 수정 미리듣기와 앞뒤 글 (다시 확인 2026-11-09, `convert-with-timestamps`)**: `previous_text`·`next_text`(선택, 문자열)와 `previous_request_ids`·`next_request_ids`(각각 최대 3개, 함께 보내면 `*_text`는 무시)가 있다. 과금 여부는 여전히 문서에 없다. 문장 미리듣기(`POST …/scenes/{n}/speak`, `docs/scene_edit/README.md`)는 앞뒤 글을 넘기지 않는다: 과금을 키 관리자가 확인하고, 앞뒤 글이 캐시 키에 들어가는 문제(이웃이 바뀌면 같은 문장도 다시 부름)를 정한 뒤에 설정으로 넣는다. 위 5-2 끝의 문장 나눠 잇기 실험(10/24)처럼 문장 조각은 끝 여운이 제각각이라, 미리듣기를 이어 들으면 영상과 쉼이 다르게 들릴 수 있다

---

## 12. 디렉터리 구조

**현재 (실제 저장소)**

```
Team-project/
├─ docs/                      # 이 문서들 + Workflow.png/svg
├─ assets/LICENSES.md         # 폰트 등 에셋 출처·라이선스
├─ samples/                   # good_deck.pptx, bad_deck.pptx, scene_example.json
├─ server/
│  ├─ api/main.py             # 빈 FastAPI 앱 (라우트 없음)
│  ├─ core/                   # config.py, db.py, models.py (7개 테이블)
│  ├─ providers/              # base.py, factory.py, llm/mock.py, tts/mock.py
│  ├─ media/                  # pptx_parse.py, cues.py
│  ├─ pipeline/               # import_.py, scene.py
│  ├─ tests/                  # 57개 (실제 API 호출 없음)
│  └─ pyproject.toml
├─ renderer/                  # Remotion (pnpm)
│  ├─ src/{index.ts, Root.tsx, layouts/TitleBullets.tsx, theme/{tokens,fonts}.ts}
│  ├─ public/fonts/           # Pretendard Regular·Bold (woff2) + OFL 라이선스
│  ├─ scripts/make-test-wav.mjs
│  └─ props.example.json
├─ src/, index.html, vite.config.js, package.json   # 초기 Vite 프로토타입 (미정리)
├─ tmp/                       # 실행 결과 (git 제외)
└─ .env.example
```

**목표 (예정 항목 포함)**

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

### 11-2. Claude LLM (공식 문서 확인 2026-10-17, `server/providers/llm/claude.py`)

- 확인한 페이지: platform.claude.com/docs 의 `api/messages`, `api/errors`, `api/versioning`, `about-claude/models/overview` (docs.claude.com 은 여기로 리다이렉트됨)
- 엔드포인트: `POST https://api.anthropic.com/v1/messages`
- 헤더: `x-api-key`, `anthropic-version: 2023-06-01`(문서상 최신 값), `content-type: application/json`. 키는 환경변수 `ANTHROPIC_API_KEY` 또는 루트 `.env` (`Settings.anthropic_api_key`, `SecretStr`). 환경변수가 우선.
- 요청 본문: `model`, `max_tokens`(필수), 최상위 `system`, `messages:[{role:"user", content}]`, `thinking`
- 응답: `content` 블록 배열(`type:"text"`의 `text`, `type:"thinking"` 블록이 섞일 수 있음 → text 블록만 이어 붙임), `usage.input_tokens`/`output_tokens`(캐시 관련 필드는 null일 수 있음, 쓰지 않음), `stop_reason`(`end_turn`, `max_tokens`, `refusal` 등)
- 에러 본문: `{"type":"error","error":{"type","message"},"request_id"}`. 400 `invalid_request_error`(지출 한도 도달도 400), 401 `authentication_error`, 402 `billing_error`, 403 `permission_error`, 404 `not_found_error`, 413 `request_too_large`, 429 `rate_limit_error`, 500 `api_error`, 504 `timeout_error`, 529 `overloaded_error`. 우리는 상태 코드와 `error.type`, 키를 지운 메시지 앞 200자만 예외에 담는다.
  - **오류 메시지 형식 (2026-10-17 보강)**: `Claude 응답 오류 <상태코드> <error.type>: <message 앞 200자>`. `sk-ant-...` 형태 문자열(실제 키 포함)은 `sk-ant-***`로 가린다. 예외는 `status`, `error_type`, `request_id` 속성을 가진다. 대본 생성기가 예외를 감싸도 `__cause__`로 남고, CLI는 원인 줄(`error: Claude 응답 오류 …`)을 먼저 출력한다.
  - 파일(`cost_log.jsonl`, `errors.json`)에는 `error_type`과 `request_id`만 쓴다(안전한 형태일 때만: type은 소문자·`_`, request_id는 `req_`+영숫자). `error.message` 원문은 파일에 쓰지 않는다.
- **thinking**: thinking 토큰은 출력 토큰으로 과금되고 `max_tokens`에 포함된다. `thinking`을 생략하면 adaptive. 끄는 방법은 모델마다 다르다.
  - Haiku 5.5: `{"type":"disabled"}` 가능 / Sonnet 5.5: `disabled`는 400, `{"type":"between_tools"}` 사용 / Opus 5.5·Fable 5.1: 끌 수 없음
  - Haiku·Sonnet 5.5는 `xhigh`·`max` effort와 함께 쓰면 400 (우리는 effort를 보내지 않음)
  - 코드의 `THINKING_BY_MODEL` 표가 이 규칙을 담는다. **표에 없는 모델(Opus, Fable, 미등록)은 호출하지 않고 `LLMConfigError`** (지원 모델 `claude-haiku-5-5`, `claude-sonnet-5-5`를 메시지로 안내). `max_tokens`를 자동으로 올리지 않는다.
- 모델·요금(USD/백만 토큰, 입력/출력): Haiku 5.5 `claude-haiku-5-5` **From** 0.10/0.50, Sonnet 5.5 `claude-sonnet-5-5` 2/10, (Opus 5.5 4/20, Fable 5.1 10/50 은 지원하지 않음). Haiku의 "From"은 최저가일 수 있어 비용은 항상 **추정**이다 (`cost_usd_estimate`, `estimated:true`, Haiku 줄에 `price_note: "from-price, lower bound"`). 기본 모델은 `LLM_MODEL=claude-haiku-5-5`.
- 못 확인한 것: 구조화 출력(`output_config.format`)의 상세 스키마(사용하지 않음, JSON은 프롬프트로 요청하고 직접 검증), 한국어 글자당 토큰 수, Haiku "From" 가격의 적용 조건(pricing 페이지 미확인), 실제 응답의 블록 모양(문서 기준으로 구현, 첫 실호출에서 확인 필요)
- 안전장치: `PROVIDER_MODE=real`에서만 factory가 ClaudeLLM을 줌(기본 mock) / `max_tokens` 상한 `LLM_MAX_TOKENS`(기본 600) / 입력(system+prompt) 글자 수 상한 `LLM_MAX_INPUT_CHARS`(기본 4000, 초과 시 호출 없이 `LLMLimitError`) / 디스크 캐시 `tmp/llm_cache/`(키 = 모델+thinking+max_tokens+system+prompt+스키마 이름, 스키마 검증을 통과한 응답만 저장) / 잘림(`stop_reason=max_tokens`)은 `LLMTruncatedError`, 다시 호출하지 않음 / 호출마다 `tmp/cost_log.jsonl` 한 줄 (`ts, provider, model, input_tokens, output_tokens, cached, status, cost_usd_estimate, estimated, price_note`, 실패 시 `error_type`, `request_id`; 본문·키·`error.message`는 기록 안 함, 캐시 히트는 토큰 0)
- 첫 실호출 확인(2026-10-17): `claude-haiku-5-5`에 `thinking:{"type":"disabled"}` 포함 요청이 status 200으로 성공했고, 씬 1개 호출의 출력 토큰은 약 250이었다(`max_tokens` 600 안에 들어옴). 한국어 200자 안팎 대본이 출력 약 250토큰이다.
- 캐시는 JSON·스키마(`{script: str}`) 검증만 통과하면 저장한다. 대본 규칙(분량 등) 위반 응답도 캐시되므로, 같은 요청은 다시 호출하지 않고 검증만 다시 돌릴 수 있다 (`--replay`, 11-3).
- 재시도·재요청은 `ClaudeLLM`에 없다. 대본 생성기(`pipeline.script_gen`)만 규칙 위반 시 1회 재요청.

### 11-3. 대본 생성기 (`server/pipeline/script_gen.py`, `server/prompts/script.md`)

- 입력 `{"scenes":[{section, title, bullets(템플릿별 0~4개 등, 글자 수 한도는 템플릿·위치별: 기본 15자, `big_statement` 40자, `definition` 용어 15·정의 45자, `checklist` 항목 24자, 11-4 표), template?(기본 title_bullets), image?({path}, `image_focus` 전용), source_text?, role?(intro|body|outro), target_chars?(70)}]}` → `<out>/scenes.json`(`pipeline.lecture` 입력 형식, `voice_id:"mock"`), `result.json`, 실패 시 `errors.json`
- 검증(코드): 마커 형식·개수·순서(e1→…→eN 각 한 번, N=강조할 항목 수, 0개도 허용), 문장 50자 이내, 분량 `target_chars` ±10% (마커 제거 후). 실패 시 위반 내용을 알려 1회 재요청, 또 실패하면 `errors.json` 기록 후 중단(`scenes.json`은 쓰지 않음). 잘림·호출 상한·API 오류는 재요청 없이 바로 중단.
- `errors.json`에는 위반 종류, 씬 인덱스, 시도 횟수, 분량 숫자만 기록한다 (대본·원문·모델 응답·키 없음).
- **한계: 코드로 검증하지 못하고 프롬프트에만 의존하는 것** — (1) 원문에 없는 사실·숫자·용어를 만들지 않기, (2) 마커가 해당 글머리를 처음 말하는 구절 바로 앞에 오기. 사람이 검토해야 하며 `result.json`의 `notes`에도 적는다.
- **강조 위치 맞춤 (2026-10-26, `server/media/cue_align.py`)**: 위 (2)를 코드로 보완한다. 대본이 검증을 통과한 뒤(mock, real 모두) 마커마다 그 항목 글(`script_gen.cue_targets`: `bullets`, 설명형 밑줄 `marks`가 있으면 그것, 그림 `e1`은 대상 아님)을 찾아, 찾은 글자가 든 **어절의 첫 글자 바로 앞**으로 마커를 옮긴다. 찾는 범위는 마커가 있는 문장의 시작(앞 마커 바로 뒤 글자부터) ~ 다음 마커의 원래 위치 앞이다. 앞 문장으로는 가지 않아 도입 문장의 미리 보기 나열로 강조가 몰리지 않고, 같은 낱말을 가진 앞 항목의 어절로 끌려가지도 않는다. 찾는 말은 항목 글 전체, 없으면 항목의 낱말(2글자 이상, 뒤 조사를 뗀 것) 중 범위에서 가장 먼저 나오는 것이다. 못 찾으면 그대로 둔다. **`clean_text`는 바뀌지 않으므로** 음성, 음성 캐시, `script_hash`, 분량이 그대로이고 큐 시각만 바뀐다. 옮긴 기록은 `result.json` `scenes[].cue_moves`(`marker`, `from`, `to`: `clean_text` 글자 위치)에 **옮겼을 때만** 남고 터미널에 한 줄 요약이 나온다. mock 대본은 마커가 이미 항목 바로 앞이라 바뀌지 않는다(good_deck, bad_deck의 `scenes.json`, `result.json` 바이트 동일). 뜻으로만 말하고 낱말이 대본에 없으면 옮기지 못한다.
- **설명형 프롬프트 (2026-10-23)**: `script.md` 끝에 `screen:explain_*`, `markers:explain_*`, 공통 `markers:explain_common`(마커 위치, 마커 뒤 핵심 단어를 직접 말하기, 조사만 오면 안 됨, 화면 문장을 그대로 읽지 않고 쉽게 풀거나 원문·노트 범위 안의 예로 말하기), `items:explain_fanout|table|callout`(마커 없는 `hub`·`columns`·`badge` 줄, 표는 행마다 칸 표시 ✓ ✗ -), `items:warn`, `source:empty_explain_*`를 더했다. 기존 섹션 문구는 바뀌지 않았고 기존 템플릿의 프롬프트는 바이트까지 같다. mock 대본(`_explainer_core`)은 화면 글을 끼워 넣지 않는다. 가짜 응답으로만 시험했고 실호출로는 확인하지 않았다. `--dry-run`(새 옵션)은 검증만 하고 예상 Claude 호출 수와 ElevenLabs 글자 수(`target_chars` 합, ±10%)를 출력한다(외부 호출 0회, 파일 안 씀).
- **한계: 그림 씬 프롬프트는 가짜 응답으로만 시험했다 (실호출 확인 필요, 2026-10-18)**: `image_focus` 씬의 프롬프트(`script.md`의 `screen:image_*`, `markers:image_*`, `items:image`, `source:empty_image_*`)와 mock 대본은 가짜 LLM 응답으로만 시험했고 실제 Claude 호출로는 확인하지 못했다. 코드가 확인하는 것은 마커 형식·개수(그림 e1 + 캡션 수)·순서와 분량뿐이다. 다음은 코드로 검증할 수 없고 프롬프트에만 의존하므로 실호출 결과를 사람이 확인해야 한다: (1) LLM 은 그림을 못 보므로 대본이 그림 내용을 지어내거나 설명하지 않는지("이 그림을 보면" 수준으로만 가리키는지), (2) `{{e1}}`이 그림을 처음 가리키는 구절 앞에 오는지, (3) 본문·노트가 없는 그림 씬의 낮은 목표(intro 100 / body 60 / outro 100자)를 ±10% 안에서 맞추는지. `result.json`의 `notes`에 그림 씬이 있을 때만 이 사실이 기록된다.
- real 모드 안전장치: 씬 최대 10개(`--max-scenes`), 시작 전 "씬 N개, 모델 X, 예상 호출 N회" 출력, 호출마다 비용 로그. mock은 `--llm mock`(기본)으로 외부 호출 없이 결정적 템플릿 대본을 만든다.
- **분량 위반 상세 (2026-10-17)**: `length_out_of_range`에 `direction`(`over`/`under`), `diff_chars`(허용 범위 가장자리까지), `diff_from_target`(목표까지)을 넣는다. `errors.json`에도 기록된다(숫자뿐). 재요청 프롬프트는 "약 N자 줄이세요 / 늘리세요, 목표는 T자, 허용 A~B자"처럼 구체적인 숫자로 안내한다. 실패 시 터미널에 시도별 위반 요약(글자 수, 허용 범위, 초과·부족, 목표 대비 배율)을 출력한다. 본문은 출력하지 않는다.
- **`--allow-length-warning` (기본 꺼짐, 2026-10-18)**: 마지막(2차) 시도에 남은 hard 위반이 `length_out_of_range`와 `sentence_too_long`뿐이면 중단하지 않고 경고와 함께 통과시킨다. 마커 형식·개수·순서·중복, 빈 대본, JSON 오류, API 오류(잘림·상한 등)는 켜도 그대로 중단한다. 2차가 JSON 오류면 1차 대본으로 되돌아가지 않는다. 통과한 씬은 `result.json` 의 `scenes[].length_warnings`(위반 종류와 숫자: 글자 수, 목표, 허용 범위, 초과·부족, 문장 번호·글자 수·최대. 본문 없음)에 기록하고, 켠 경우에만 최상위에 `allow_length_warning`, `length_warning_scenes` 와 `notes` 한 줄이 붙는다. 터미널에는 `⚠ 경고 통과: 씬 N — …` 와 끝에 요약이 나온다. `errors.json` 은 만들지 않는다. mock 템플릿 경로에도 같은 규칙이 적용된다. 끈 상태(기본)의 동작·출력·`result.json` 은 이전과 같다.
- **허용 폭 상수**: 분량 합격 폭은 `LENGTH_TOLERANCE`(0.10) 한 곳이고 `length_range(target, tolerance=LENGTH_TOLERANCE)` 가 쓴다. 합격 판정은 그대로 ±10%다. `script.md` 의 "±10%" 문구는 프롬프트 불변 때문에 글자로 남아 있고, 상수와 어긋나면 `test_prompt_tolerance_text_matches_constant` 가 실패한다.
- **`--debug-save-raw` (기본 꺼짐)**: 실패한 씬의 모델 응답 대본만 `<out>/debug_raw.txt`에 시도별로 저장한다. 프롬프트·원문·키는 넣지 않으며 `errors.json`·`cost_log`에는 여전히 본문이 없다. 성공하거나 API 오류로 끝나면 만들지 않고, 실행을 시작할 때 이전 파일은 지운다.
- **`--replay` (캐시 전용 검증)**: `http_post`가 항상 예외를 내므로 네트워크가 구조적으로 불가능하고, API 키가 없어도 동작하며, 비용 로그를 건드리지 않는다. 캐시 키(모델, system·user 프롬프트, `max_tokens`, thinking 설정)가 처음 호출 때와 다르면 "캐시 없음"으로 중단한다. **`target_chars`를 바꾸면 프롬프트가 달라져 캐시가 맞지 않는다.** 재요청 프롬프트 문구를 바꾼 경우도 마찬가지로 재요청 캐시는 맞지 않는다.
- **분량 목표를 키운 이유 (2026-10-17)**: 첫 실호출에서 intro 목표 80자에 모델이 206자와 213자(재요청 포함)를 써서 `length_out_of_range`로 중단됐다. 마커·구어체·문장 길이는 모두 정상이었다. 훅 1문장 + 설명 + 키워드 3개 언급을 80자(약 11초)에 담기는 어렵다고 보고, 샘플 `target_chars`를 intro 160, body 140, outro 170(약 22초, 19초, 23초, 0.135초/자 기준)으로 올렸다. ±10% 규칙은 그대로이며, 이 값은 다음 실호출 결과를 보고 조정한다.

#### 11-3-1. `target_chars` 의 의미와 문장 수 환산 (2026-10-17)

**`target_chars`(목표 분량)는 프롬프트에서 문장 수로 환산해 지시한다. 모델이 글자 수를 직접 세지 못하기 때문이다.** 합격 판정은 여전히 마커를 뺀 글자 수 ±10% 규칙이다.

측정 근거 (실호출, `claude-haiku-5-5`, intro 씬, 글자 수로만 지시했을 때):

| 목표(target_chars) | 응답 글자 수 (1차 / 재요청) | 문장 수 (1차 / 재요청) | 문장당 평균 |
|---|---|---|---|
| 80 | 206 / 213 | 5 / 5 | 41.2 / 42.6 |
| 160 | 239 / 227 | 7 / 7 | 34.1 / 32.4 |
| 230 | 351 / 290 | 9 / 9 | 39.0 / 32.2 |

- 목표를 올려도 응답이 비례해서 올라갔다. 모델은 글자 수가 아니라 문장 수를 정하고 있었다. 문장은 5, 7, 9개로 늘었다.
- 재요청에서 "N자 줄이세요"를 받아도 **문장 수는 바뀌지 않고** 문장만 짧아졌다 (5→5, 7→7, 9→9. 글자 수는 351→290처럼 일부만 줄었다).
- 6개 응답 42문장의 문장당 길이: 평균 35.5자, 중앙값 36.5자, 최소 15자, 최대 60자 (50자 초과 1개). 훅·키워드 3개 언급 등 구조상 intro는 목표 80자에서도 5문장이 나왔다.
- 마커 개수·순서, 구어체는 정상이었고 위반은 분량(과 한 번의 60자 문장)뿐이었다. 그래서 문장 수를 기준으로 지시하도록 바꿨다.

계산식 (`server/pipeline/script_gen.py` 의 `sentence_plan(role, target_chars, 항목 수)` 한 함수. **프롬프트, 검증(soft), 문서가 모두 이 함수를 쓴다**):

```
N = max(최소 문장 수(role, 항목 수), round(target_chars / 40))     # 반올림은 .5 를 올림
c = target_chars / N
c > 44 이면 N 을 하나씩 늘린다 (평균이 50자 상한에 가까워지지 않게)
문장당 글자 범위 = (c - 8) ~ (c + 8), 15자 이상 50자 이하로 자름
최소 문장 수 = max(1, 기본(role) + 항목 수), 기본: intro 1 (훅), body 0, outro 2 (요약 + 마무리, 다음 강의 예고는 하지 않는다). 항목이 3개면 intro 4 / body 3 / outro 5
항목 0개(section_title): intro 1, body 1, outro 2 — 목표 60~100자이면 round(목표/40)로 2~3문장
```

- 평균 40자는 관측 평균(35.5자)보다 약간 높고 50자 상한 안에 남는 값이다. 45자로 잡으면 50자를 넘는 문장이 늘 가능성이 커서 쓰지 않았다.
- 샘플 값(`samples/slides_example.json`): intro 230 → 6문장(문장당 30~46자), body 200 → 5문장(32~48자), outro 230 → 6문장(30~46자).
- 그림 씬(`image_focus`)은 N = 마커 수 = 캡션 수 + 1 이다 (그림이 `e1`). 프롬프트는 "e1은 그림입니다. 그림 내용을 설명하지 말고 원문 텍스트와 발표자 노트 범위 안에서만 말하며 '이 그림을 보면' 정도로 가리킵니다"를 담고, 키워드 목록은 `e1: (그림…)`, `e2: 캡션`… 순서다. 그림이 없는 씬의 프롬프트는 변경 전과 글자 단위로 같다 (30가지 경우의 해시를 `tests/test_script_gen_image.py`가 고정). 그 밖에는 항목 수가 1~4개 또는 0개여도 같은 규칙이다. `script.md`의 화면 설명, 마커 규칙(4번), 키워드 목록, 원문 없음 문구는 N에 맞는 섹션(`screen:items|none`, `markers:items|none`, `items:none`, `source:empty_items|empty_none`)으로 채워진다. 마커가 0개인 씬(section_title)은 마커를 쓰지 않고 제목 범위 안에서만 말하게 한다. 3개짜리 씬의 프롬프트는 기존 규칙(원문 충실, 마커 순서·위치, 문장 수 우선, 분량)을 모두 담으며 `tests/test_script_gen.py`가 문구 단위로 확인한다. 문구를 일반화해서 3개짜리 프롬프트도 글자가 달라졌으므로 **이전 real 응답 캐시는 맞지 않는다** (`--replay`는 캐시 없음으로 중단).
- 프롬프트(`server/prompts/script.md` 5번)에는 "정확히 N문장, 각 문장 lo~hi자(평균 약 c자)", **"문장 수를 지키는 것이 글자 수를 맞추는 것보다 우선"**, 그리고 결과로 나올 글자 수 범위(±10%)를 함께 적는다.
- 재요청 안내는 문장 수를 맨 앞에 둔다: "현재 M문장입니다. 정확히 N문장으로 줄이세요/늘리세요." 그 아래에 글자 수 안내("약 K자 줄이세요, 목표는 T자")가 따른다.
- 목표가 role 최소 문장 수에 비해 너무 작아 문장당 평균이 15자 미만이면 실행 시작 때 경고를 출력한다 (예: outro 50자 → 5문장, 평균 10자).

검증 (soft = 기록만, 합격/불합격에 영향 없음):

- 합격 조건(hard)은 그대로다: 마커 형식·개수·순서, 문장 50자 이내, 분량 ±10%.
- `sentence_count`(문장 수가 `sentence_plan` 과 다름: `found`, `expected`, `direction`, `diff_sentences`)와 `sentence_too_short`(15자 미만 문장)는 soft 로 `soft: true` 를 붙여 기록한다. hard 위반이 있어 실패했을 때 `errors.json` 과 터미널 요약("[참고] 문장 수 9개 (기대 6개, 3개 초과)")에 숫자로 나오고, 성공한 씬은 `result.json` 의 `soft` 에 남는다 (`sentences`, `sentences_planned` 포함). 본문은 기록하지 않는다.
- soft 위반만 있는 대본은 합격하고 재요청하지 않는다 (분량이 범위 안이면 6문장이든 7문장이든 쓸 만하다고 본다).
- 실호출 결과: 문장 수 지시로 바꾼 뒤 씬 3개가 재요청 없이 통과(intro 6/6문장, body 5/5문장, outro 8/6문장[soft]), 호출 3회, 약 $0.0008. 같은 대본이 진짜 음성으로 84초(글자당 약 0.135초).

### 11-4. 슬라이드 → 씬 입력 변환 (`server/pipeline/slides_to_scenes.py`, `server/prompts/keywords.md`)

`python -m pipeline.slides_to_scenes <slides.json> --out <dir> [--llm mock|real] [--max-scenes N]` → `<dir>/scenes_input.json`(11-3 입력 형식 그대로) + `<dir>/plan.json`(슬라이드별 처리 기록, **슬라이드 본문·키워드·노트 없음**, 숫자와 코드만).

- **규칙 기반이 기본**이다 (`--llm mock`, 외부 호출 0회). `--llm real`은 "후보 번호 고르기"에만 쓴다: 규칙이 원문 부분 문자열 후보를 만들고, 후보가 필요한 개수보다 많을 때만 LLM이 `{"picks":[번호…]}`를 돌려준다. LLM이 문장을 쓰지 않으므로 원문에 없는 말이 섞일 수 없다. 번호가 잘못되면(중복, 개수, 범위) 규칙으로 되돌아가고 plan에 `selected_by: llm_fallback`을 남긴다. 기존 `ClaudeLLM`(캐시, 비용 로그)을 그대로 쓰고, `--max-scenes`는 이 단계에서는 **LLM 후보 고르기 호출 수 상한**(기본 10)이다. 상한을 넘으면 호출 전에 중단한다.
- 건너뛰는 슬라이드 (`reason`): `no_text`(텍스트가 전혀 없음), `greeting_only`(본문이 인사뿐이거나, 본문 없이 제목이 30자 이내 인사말), `trailing_divider_skipped`(끝에 오는 구분 슬라이드), `cover_only`(표지뿐인 덱), `table_slide`, `code_slide`(아래 임시 휴리스틱), `complex_shapes`(`empty_shape_count` ≥ **10**, 경고 포함), `no_title`, `keyword_not_in_source`, `validation_failed`, `hidden_slide`, `build_step`. (`title_only`는 더 이상 건너뛰는 사유가 아니다: D1b-2부터 `section_title` 씬이 된다. `image_slide`는 폐지됐다: 쓸 만한 그림이 있으면 `image_focus` 씬이 된다. `too_few_items`는 없어졌다: 항목 수만큼 씬을 만든다.)
- **숨긴 슬라이드와 쌓아 보여 주기 (2026-10-26)**: `hidden_slide`: PowerPoint에서 숨긴 슬라이드(`<p:sld show="0">`, 파서가 `slides.json`에 `"hidden": true`를 그 슬라이드에만 쓴다)는 슬라이드쇼처럼 건너뛴다. 표지 판정은 첫 **보이는** 슬라이드에 한다. `build_step`: 애니메이션 대신 슬라이드를 복사해 한 줄씩 늘려 가는 덱에서, 보이는 순서로 바로 다음 슬라이드가 같은 첫 문단(제목)으로 시작하고 앞 슬라이드의 문단(읽는 순서, 반복 푸터 제외)을 순서대로 모두 가지며 더 많고, 앞 슬라이드의 그림(바이트)을 모두 가지고, 앞 슬라이드에 표가 없으면 앞 슬라이드를 건너뛴다(`build_step_slides`). 앞 슬라이드의 노트는 다음 슬라이드에 없으면 그 노트 앞에 붙인다(대본 근거를 잃지 않게). 첫 보이는 슬라이드(표지 후보)는 대상이 아니다. 같은 글을 되풀이하는 슬라이드(목차 반복)는 "더 많음" 조건에 걸리지 않아 그대로다. `good_deck`, `bad_deck`은 해당 없음(바이트 동일).
- `code_slide` (**임시 휴리스틱**, code 템플릿이 생기면 대체): 본문 문단 중 코드로 보이는 것(`#include`·`#define` 시작, `;` `{` `}` 끝, `name(...)` 뒤 `;`·`{`, 한 문단에 `;` 2개 이상 등)의 단위 수가 3 이상이고 본문 전체 단위의 50% 이상이면 건너뛴다. 사유와 숫자(`code_units`, `other_paragraphs`)만 plan.json에 남긴다. 샘플 PPT와 ch8(12장)에 코드 슬라이드가 없어 **합성 슬라이드 단위 테스트로만 확인**했고, 일반 설명 슬라이드가 걸린 사례는 없었다(ch8 12장 전부 코드 단위 0). 사유는 plan.json과 터미널 한 줄에 남는다. 기준값 10은 **샘플 두 개에 맞춘 약한 신호**다(good_deck 정상 슬라이드는 최대 8개, bad_deck 5번이 11개). plan.json `constants`에 쓴 값을 기록한다.
- 항목 추출: 글머리가 있으면 글머리 문단, 없으면 카드(x열 3개 이상, 열마다 항목, 첫 줄이 제목) 또는 행(왼쪽 요소가 제목, 앞의 번호는 뗌). 한 요소의 여러 문단은 문단마다 항목. 한 문단에 문장이 둘 이상이면 문단형으로 보고 씬 1개로 처리한다.
- 분할: 항목 수만큼 글머리로 쓴다 (한 씬 최대 4개). 5개 이상이면 씬 수를 `ceil(n/4)`로 하고 크기를 고르게 나눈다 (5 → 3+2, 7 → 4+3, 9 → 3+3+3, 같은 section, 큰 묶음이 앞). **개수를 맞추려고 문장에서 채우거나 앞 씬 항목을 되풀이하지 않는다** (`keywords_filled_from_sentences`, `overlap`, `too_few_items` 폐지). 글머리가 없는 문단형 슬라이드만 문장 후보에서 최대 3개를 고르고(규칙, 또는 LLM 번호 선택) `keywords_from_sentences`(개수, `selected_by`)를 남긴다. 씬에는 `template`이 기록된다 (선택 규칙은 아래 "템플릿 선택 규칙 (S2)").
- 키워드 15자 이내 (`title_bullets`, `steps`, `cards`, `image_focus` 캡션 기준. `checklist` 24자, `definition` 용어 15·정의 45자, `big_statement` 40자는 아래 S2 규칙이 **줄이지 않고 자격으로** 다룬다): 원문의 **연속 부분 문자열**로만 줄인다 (콜론·괄호·쉼표 앞부분 `before_punct` → 서술어를 뗀 끝쪽 어절 `tail_window` → 최후 `hard_cut`). 줄인 사실은 `shortened_keywords`에 `{scene, bullet, from_chars, to_chars, method}`(숫자)로 기록한다. 한국어 조사·어미는 단순 규칙이라 어색한 어구가 나올 수 있다 (예: 끝이 "…과정을"로 끝남). **조각 키워드 고치기 (`noun_phrase`, 2026-10-30, 중간발표 8·9쪽 "화면을 그리고", "검토하고 수정할 수 있어야")**: 줄인 키워드(`before_punct`, `tail_window`, `hard_cut`)가 끊긴 조각이면(`is_fragment_keyword`: 연결 어미·보조 용언·"~할"로 끝남, 명사+조사로 끝남, 연결 어미 어절로 시작) `noun_phrase_keyword`가 구두점 조각마다 limit 안의 연속 어절 후보를 만들어 점수로 다시 고른다. 끝 어절은 "~하다/되다" 동사면 명사까지("수정할" → "수정"), 조사가 붙었으면 조사를 뗀 형태(뗀 뒤 2글자 이상)로 만들어 항상 원문의 부분 문자열이다. 점수: 명사로 끝남 +3(아니면 -4), 연결 어미·보조 용언·부사어로 시작하거나 안에 끼면 감점, 명사구 중간에서 잘림 -2, 원래 키워드의 마지막 어절과 같은 말로 끝나면 +1. 점수가 0 이하이면 원래 키워드를 쓴다. 예: "그리고 음성까지 만들어" → "강의 화면", "검토하고 수정할 수 있어야" → "결과를 검토하고 수정". good_deck은 바뀌지 않고, bad_deck은 조각이던 키워드 5개만 바뀐다("계층으로 갈수록 소프트웨어에" → "소프트웨어", "제거되는 역캡슐화 과정을" → "…과정", "모델과 비교하여 설명하기도" → "…설명하기", "데이터가 내려가면서 헤더가" → "헤더", "위해서는 반드시 알아야" → "네트워크를 이해하기"). 실제 문장 몇 개로 정한 약한 규칙이다. `before_punct`에서 구두점 앞 조각이 번호·소제목 라벨(`label_kind`: 순서 라벨 "첫 번째", "STEP 02", "01", "①", "3단계"와 일반 소제목 `GENERIC_LABELS` "현 상황", "문제점" 등)이면 건너뛰고 다음 조각을 쓴다 (2026-10-26, "첫 번째, …"가 "첫 번째"로 줄던 문제). 라벨이 아닌 용어("API: …")는 그대로 콜론 앞부분이다.
- **코드로 강제하는 것**: (1) 모든 키워드가 슬라이드 텍스트나 노트의 부분 문자열(공백 정규화 후)이어야 하며 어기면 그 슬라이드를 건너뜀(`keyword_not_in_source`), (2) 씬이 `script_gen.validate_slides`를 통과해야 함(bullets 1~4개, 15자 이내, 어기면 `validation_failed`). 사람이 봐야 하는 것: 규칙이 고른 키워드가 슬라이드의 핵심인지.
- 보조 항목 접두어(`AUX_PREFIXES`: "참고:", "※", "예:" 등)가 붙은 항목이 키워드가 되면 제외하지 않고 `aux_item_keywords`(개수) 경고만 남긴다.
- **화면 글 길이 한도 (S1, `media/templates.py`의 `TemplateSpec.item_chars`, 검증은 `script_gen.validate_slides`)**: 템플릿과 글머리 위치별로 다르다. 기본은 15자다. `shorten`의 기본값은 15자 그대로이고, S2부터 `checklist`만 `_group_keywords`가 24자 한도를 쓴다 (자격을 통과한 씬은 항상 `as_is`라 줄이지 않는다).

  | 템플릿 | 글머리 수 | 위치별 최대 글자 수 | 강조 대상 |
  |--------|-----------|---------------------|-----------|
  | `title_bullets` | 1~4 | 각 15 | e1..eN |
  | `image_focus` | 0~3 (+그림) | 캡션 각 15 | 그림 e1, 캡션 e2.. |
  | `steps`, `cards` | 2~4 | 각 15 | e1..eN |
  | `section_title` | 0 | – | 없음 |
  | `big_statement` | 1 | 40 | e1 (핵심 문장) |
  | `definition` | 2 | 용어 15, 정의 45 | e1 용어, e2 정의 |
  | `checklist` | 2~4 | 각 24 | e1..eN (항목 순서) |

  모든 템플릿의 `max_items`가 4 이하라 `MAX_ITEMS`(4)와 `balanced_sizes`의 기본 분할 한도는 그대로다(테스트로 고정).
- definition 실호출 확인: definition 프롬프트 수정 후 실호출 3회(목표 160/170/190)에서 e1 뒤에 용어, e2 뒤에 정의 핵심 어구가 옴(3/3). 마커 바로 뒤가 조사로 시작하면 `marker_followed_by_particle` soft 경고(숫자와 종류만 기록, 합격/불합격 영향 없음)를 남긴다.
- role: 첫 씬 intro, 마지막 씬 outro, 나머지 body (씬이 1개면 intro). `target_chars`는 intro 230, body 200, outro 230. 단 `section_title` 씬은 첫 씬이면 100, 아니면 60이다 (표지가 첫 씬이면 옛 첫 본문 씬은 body 200).
- **표지 → `section_title` 씬 (D1b-2, 글 요소 상한은 C 수정에서 3 → 5개)**: 첫 슬라이드, 글머리 없는 짧은 텍스트 1~5개(`COVER_MAX_ELEMENTS`, `SECTION n` 라벨 요소는 세지 않음, 합계 120자 이내 = `COVER_MAX_CHARS`)이면 표지다 (그림이 있어도 표지: 그림은 쓰지 않고 `cover_image_ignored`(개수)만 남긴다). `bullets: []`, 그림 없음, **label 없음**. `title`은 **`font_pt`가 가장 큰 문단**(크기가 같으면 첫 문단, `font_pt`가 `None`인 문단은 크기를 아는 문단 뒤)이며, **같은 요소 안에서 바로 이어지는 같은 최대 `font_pt` 문단은 줄바꿈된 한 제목으로 보고 공백으로 합친다**(`_cover_title_span`: "API" / "이해하기" 60pt 두 문단 → "API 이해하기". 다른 요소끼리의 동률, 크기를 모르는 문단은 합치지 않는다, 합친 길이도 아래 30자 기준에 쓴다). 나머지 문단(문장 부호를 붙여)과 표지 발표자 노트(인사 문장 제외)가 `source_text`다 (노트가 먼저). 표지의 `section`은 표지 제목이지만 **섹션 정규화와 SECTION 번호 계산에서는 제외**한다. title이 **30자를 넘으면**(`COVER_TITLE_MAX_CHARS`) 옛 동작으로 되돌린다: 씬을 만들지 않고 모든 문단을 첫 본문 씬 `source_text` 앞에 합치며(`merged_into_intro`) `cover_title_too_long`(글자 수만)을 남긴다. "감사합니다", "질문 있으신 분?" 같은 짧은 인사 문장은 source_text에서 뺀다 (`greeting_removed`, 개수).
- section: `SECTION n · 이름` 라벨의 이름, 라벨이 없으면 그 슬라이드 자신의 제목.
- **제목만 있는 슬라이드(`title_only`) → `section_title` 씬 (D1b-2)**: 본문이 없고 쓸 만한 그림도 없는 슬라이드(제목이 인사말이면 `greeting_only`로 건너뜀)는 구분 씬이 된다. `source_text`는 노트. 쓸 만한 그림이 있으면 지금처럼 `image_focus`. 구분 씬은 **뒤따르는 슬라이드의 section을 바꾸지 않는다**. 라벨 요소가 없는 구분 씬의 자기 `section`은 **다음 씬의 section**이다 (자기 제목은 section이 아님: `bad_deck`의 "실제 사례"는 section이 되지 않고 "결론"의 구분 씬이 된다).
- **label (구분 씬만)**: 서버가 `SECTION n · 이름`으로 만든다. 이름 = 정규화 뒤의 section, n = 정규화된 섹션 이름의 **첫 등장 순번**(1부터, 표지 제외, 떨어져서 다시 나와도 같은 n). 접두사를 포함한 전체가 40자(`MAX_LABEL_CHARS`)를 넘으면 `SECTION n`만 쓴다. 표지에는 label이 없다.
- **끝 구분 제거**: 끝에 오는 `section_title` 씬은 모두 빼고 슬라이드에 `trailing_divider_skipped`(개수 1, plan 최상위 경고에 합계)를 남긴다. 표지만 마지막이 되면 옛 `cover_only`(씬 0개 → 변환 중단)다. 역할 배정 뒤 마지막 씬이 `section_title`이면 `SectionTitleInvariantError`를 낸다 (불변식).
- **섹션 이름 정규화 (D1b-1)**: `convert_deck`이 모든 슬라이드를 분석한 뒤 한 번 적용한다. 키 = 모든 공백 제거 + NFC + 영문 소문자(구두점은 유지), 표시 이름 = 그 키가 처음 나온 section 문자열 (표지 제외). 키가 같으면 `section`이 표시 이름으로 통일되어 띄어쓰기·대소문자만 다른 제목("인수와 매개변수"/"인수와 매개 변수")이 한 강의 묶음이 된다(`lecture.py`는 같은 문자열을 묶으므로 수정 없음). `title`은 바뀌지 않고, 씬 수·템플릿도 같다. 직접 쓴 입력 JSON(`script_gen`, `lecture`)은 정규화하지 않는다. `plan.json` 최상위 `section_merged_count` = 문자열이 바뀐 씬 수 (이름은 기록하지 않음).
- **theme 배정 (D2-S)**: 섹션 번호 n(위 label의 n과 같은 값, `section_numbers`가 한 곳에서 계산: 정규화된 섹션 이름의 첫 등장 순번, 표지 제외)에 `theme = PALETTE_IDS[(n-1) % 4]`를 배정한다 (1번 burgundy, 2 teal, 3 navy, 4 orange, **5번은 다시 burgundy**). 표지 씬은 항상 burgundy(첫 섹션도 burgundy라 표지에서 1섹션까지는 색이 같다). 구분 씬(`section_title`)은 자기 `section`(= 다음 씬의 section)의 n을 쓰므로 **뒤따르는 섹션의 색**이고, 같은 섹션의 모든 씬(분할된 씬 포함)은 같은 theme이며 떨어져서 다시 나오는 같은 이름(정규화 뒤)은 첫 순번의 theme이다. `scenes_input.json`의 모든 씬에 `theme`을 **항상** 넣는다(burgundy도 명시). 직접 쓴 입력 JSON(`script_gen`, `lecture`)에는 배정하지 않으므로 theme이 없으면 그대로 통과하고 렌더러가 기본(burgundy)을 쓴다. `plan.json`에는 슬라이드마다 `section_numbers`(씬별 n, 표지는 null)와 `themes`(팔레트 ID)만 남기고 섹션 이름·제목 글자는 넣지 않으며, `constants.theme`에 `palette_ids`와 `cover`가 있다. 건너뛴 슬라이드에는 이 두 키가 없다.
- `convert_deck` 순서: 전체 분석 → 끝 구분 제거 → 구분 씬 section 채우기 → diversify → 섹션 정규화 → 구분 씬 label → theme 배정 → (긴 표지 합치기) → role과 target. `diversify`에서 `section_title`은 바뀌지 않는 템플릿이고 `template_runs`에서 제외한다. `plan.json` `constants.section_title`에 상수(`cover_title_max_chars` 30, `label_max_chars` 40, `target_chars`)와 경고 코드를 기록하며 label과 제목 글자는 넣지 않는다.
**템플릿 선택 규칙 (S2, `choose_template`, 결정적, LLM 없음)**

우선순위: `image_focus` > `steps`(번호/화살표/제목) > `checklist` > `definition` > `big_statement` > `cards` > `title_bullets`. 위치에 따라 충돌하면 이 순서가 이긴다. 새 3종은 **자르지 않고 자격을 따진다**: 원문이 템플릿 한도(`item_chars`) 이하일 때만 고르고, 아니면 다음 순위로 간다. 순서형(번호·제목 키워드) 슬라이드가 `steps`가 못 되면 새 템플릿도 쓰지 않는다.

| 템플릿 | 조건 | 이유 코드 | 탈락 사유 코드 (신호는 있으나 자격 미달) |
|--------|------|-----------|-------------------------------------------|
| `image_focus` | 쓸 만한 그림 | `image` | – |
| `steps` | 항목 2~4개이고 번호 글머리(자동 2개 이상) / 번호 접두어 2개 이상 / **화살표 `arrow_signal`** (열 배치 카드 2~4개, 화살표 요소 n-1개 이상) / 제목 키워드(단계·순서·과정·절차). 이유 우선순위 `numbered_auto` > `numbered_prefix` > `arrow_signal` > `title_keyword` | 왼쪽 4개 | – (5개 이상이면 `steps`가 아니라 `default`, 순서형 표시) |
| `checklist` | 제목에 요약·정리·체크·결론·핵심이 있고, 또는 마지막 본문 씬이고, 항목 2~4개가 모두 24자 이하 | `summary_title`(제목), `last_slide_short`(마지막 씬) | `checklist_not_items`(문단형), `checklist_item_count`(2~4개 아님), `checklist_item_too_long`(25자 이상) |
| `definition` | 본문이 "용어: 정의" 한 쌍(첫 콜론, 반각·전각)뿐이고 용어 15자·정의 45자 이하. 문단형에서 첫 문장을 쪼개지 않는다. `10:30 시작`, `http://…`, 보조 접두어(`참고:` 등)는 쌍이 아니다 | `term_colon_pair` | `definition_term_too_long`, `definition_def_too_long` |
| `big_statement` | 그림 없음, 본문이 마침표(`.` `。`)로 끝나는 한 문장 40자 이하 (마침표까지 그대로) | `single_statement` | `statement_too_long` |
| `cards` | 열 배치 / 3~4개 모두 10자 이하 | `columns`, `short_items` | – |
| `title_bullets` | 그 밖 | `default` | – |

- 본문 장식 판정(S2a): `is_decoration` 한 곳에서 한다. 글자 수가 `DECOR_MAX_CHARS`(2) 이하이면 장식이지만, **한글·영문 글자로만 된 2글자 텍스트는 장식이 아니다** ("포장", "UI"는 남고 "1", "›", "A1"은 버린다). 기준은 `plan.json` `constants.body_filter`에 기록한다. 예전 `len > 2` 필터는 good_deck 4번의 카드 제목 "포장"을 버려 제목이 둘째 줄("전송 계층")이 됐다. 버린 화살표 요소(`ARROW_GLYPHS`)의 수가 `arrow_signal`에 쓰인다.
- `last_slide_short`는 끝 구분 씬을 뺀 뒤에야 마지막 씬을 알 수 있어 `convert_deck`의 `promote_last_checklist`가 정한다 (이미 `title_bullets`, `cards`로 정해진 씬만 승격).
- 씬마다 **후보 목록**(`SceneMeta.cands`, plan `template_candidates`)을 갖는다: 규칙을 통과한 템플릿 + 원래 규칙의 선택(`cards`/`title_bullets`). 후보마다 그 템플릿 규칙으로 만든 키워드(`Cand.bullets`)와 `shortened` 기록을 갖고 항목 수·글자 수 계약을 지키는 것만 남는다. 새 템플릿 씬이 연속 방지로 `title_bullets`로 내려가면 그 키워드는 예전 규칙(15자로 줄임)으로 만든 것이다.
- 연속 방지 `diversify` (결정적, 정렬·무작위 없음): 1) 한 슬라이드에서 나뉜 씬은 지금처럼 `title_bullets`/`cards` 번갈아 (`split_alternate`, 변경 없음). 2) 왼쪽부터 훑어 위반이 생기면 그 창 안의 씬 하나를 **후보 목록 안에서만** 바꾼다. 위반 종류와 조정 코드: 같은 템플릿 3연속 `swap_run`, 카드형(`cards`, `steps`, `checklist`) 3연속 `swap_family`, 어두운 배경(`section_title`, `big_statement`)이 `big_statement`와 인접 `swap_dark`. 근거가 `default`인 씬부터, 그다음은 뒤쪽 씬부터 시도하고 위반 수가 **줄어드는 바꿈만** 하되, **그 바꿈이 이전에 없던 새 위반(예: 새 3연속)을 만들면 거절**하고 다음 후보를 시도한다 (C 수정: 한 번 훑는 중 이미 지나간 위치에 새 3연속을 남기지 않기 위해. 이유 코드는 그대로 `swap_run`/`swap_family`/`swap_dark`). 강한 신호(그림, 번호/화살표/제목 `steps`, 제목 `summary_title` checklist), 구분 씬, 순서형 슬라이드는 바꾸지 않고 경고만 남긴다 (`last_slide_short` checklist는 약한 근거라 바뀔 수 있다).
- plan.json (모두 코드, 본문 없음): 슬라이드마다 `template_reasons`(선택 이유), `template_rejects`(탈락 사유, 씬마다 목록), `template_candidates`, `template_adjust`(`split_alternate`, `swap_run`, `swap_family`, `swap_dark`). 최상위 경고 `template_run`(같은 템플릿 3연속, 또는 `template: "card_family"`로 서로 다른 카드형 3연속)과 `dark_adjacent`(`scenes`: 쌍). `constants.template_selection`에 `priority`, `checklist`, `definition`, `big_statement`, `families`, `strong_reasons`, `constants.body_filter`에 장식 기준이 있다.
- 프롬프트의 화면 종류는 `title_bullets`·`cards`·`steps`가 같아 이들 사이의 바꿈은 대본·TTS 캐시를 건드리지 않지만, 새 3종으로 바뀐 씬은 프롬프트가 달라 대본 캐시가 새로 만들어진다 (5-2).
- **C 수정 전/후 실측 (2026-10-21, 실제 팀 덱 `api_adult.pptx` 10장, 로컬 전용·저장소에 없음, mock, 숫자만)**: 변경 전 13씬 (`image_focus` 1, `cards` 5, `title_bullets` 6, `checklist` 1), 경고 `template_run`(title_bullets 씬 4~6, 3개) + `exceeds_script_gen_default_max`(13 > 10). 1번 슬라이드(글 요소 4개 = 문단 5개, 합계 51자, 글머리 없음, 큰 그림 1장)가 요소 4개 > 3으로 표지에서 탈락해 `image_focus`가 되고 라벨 문구가 첫 섹션 이름이 됐다. 변경 후 13씬 (`section_title` 1, `cards` 5, `title_bullets` 6, `checklist` 1), `template_run` 경고 0건, 표지 title은 두 줄 제목을 합친 8자("API 이해하기"), `cover_image_ignored` 1, 첫 섹션 이름은 슬라이드 2의 이름. 연속이 안 풀린 원인: 씬 6(slide 4의 두 번째 씬, 근거 `default`)을 바꿔 cards 3연속(6~8)을 풀자 새 title_bullets 3연속(4~6)이 생겼고 위반 수가 2→1로 줄어 허용됐으나 이미 지나간 위치라 다시 보지 않았다 (후보와 항목 수는 문제가 아니었다). 이제 새 위반을 만드는 바꿈은 거절하므로 그 씬은 그대로(`split_alternate` 유지)이고 slide 8의 첫 씬이 `swap_run`으로 바뀐다. 같은 슬라이드의 두 씬이 같은 템플릿이 되는 경우가 생길 수 있으나 같은 슬라이드의 연속이라 오히려 레이아웃이 이어져 읽기 쉽다. `good_deck`, `bad_deck`은 변경 전/후 `plan.json`과 `scenes_input.json`이 바이트 동일. mock으로 끝까지 실행: 13씬, 강의 2개 439.9초, 표지 프레임(씬 시작 후 2초)은 어두운 배경에 흰 제목으로 정상 렌더.
- **반복 글(푸터, 쪽 번호)과 제목 중복 제외 (F 수정, 2026-10-21)**: 실제 덱(`api_adult`)에서 cards 씬의 첫 항목으로 "API 이해하기 · 02" 같은 쪽 번호 푸터와 슬라이드 제목이 들어갔다. 원인 두 가지. (1) 푸터는 글자 수 13자·12pt·`box [78,982,1714,38]`의 일반 글 상자인데 장식 필터는 2자 이하만 보고, 열 군집이 x=78을 가장 왼쪽 "열"로 만들어 첫 항목이 됐다. (2) 제목은 코드가 "위치상 첫 글 요소"로 정하는데 이 덱은 그 위에 13pt 소제목("01 · 정의")이 있어 소제목이 `title`이 되고, 36~52pt 진짜 제목은 본문 요소가 되어 같은 x 열의 첫 줄(항목)이 됐다 (제목 placeholder 여부는 파서가 기록하지 않으므로 보지 않는다).
  - **반복 글 제외 (`repeated_footer`)**: `convert_deck`이 분석 전에 덱 전체를 한 번 훑어(`repeated_footer_indexes`, 로고 그림 규칙 `IMAGE_LOGO_MIN_SLIDES`와 같은 방식) 글 요소를 뺀다. 키 = 정규화한 글의 숫자열을 `#`으로 바꾼 것 (`API 이해하기 · 02` → `API 이해하기 · #`). 같은 키가 box 왼쪽 위 (x, y) 허용 오차 `FOOTER_POS_TOL_PX`(24px) 안에 `FOOTER_MIN_SLIDES`(3)장 이상의 **서로 다른 슬라이드**에 있으면 반복 글이다. 후보 조건: 40자 이하(`FOOTER_MAX_CHARS`), 글자(한글·영문)가 2개 이상이거나 숫자와 구분 기호뿐인 쪽 번호 꼴(`2 / 10`), `SECTION n` 라벨 아님, **box 세로 중심이 캔버스 아래 15% 띠**(`FOOTER_BAND_TOP_RATIO` 0.85)에 있음. 띠 조건은 요구 사항에 없던 안전장치다: 같은 위치에 숫자만 다르게 반복되는 제목("예제 1, 2, 3")이나 본문 값("30분 소요")이 푸터로 오인되어 슬라이드가 `no_title`로 건너뛰어지는 것을 막는다 (그 대가로 위쪽 머리글 반복은 잡지 못한다). 제외한 요소는 표지 판정, 라벨, 제목, 본문, `source_text` 어디에도 들어가지 않는다. `corpus`(원문 보존 검사)는 그대로라 키워드는 계속 원문의 부분 문자열이다.
  - **제목 중복 제외 (`title_duplicate_removed`)**: 본문 **문단**이 제목과 같거나 제목의 앞부분(`TITLE_PREFIX_MIN_CHARS` 6자 이상, 15자로 잘린 키워드 포함)이면 뺀다. 비교 대상 제목은 `title`과, 소제목 아래의 화면 제목(`screen_title`: 첫 글 요소의 `font_pt`를 알고, 본문 첫 요소가 글머리 없는 단일 문단이며 글자 크기가 `EYEBROW_FONT_RATIO` 1.5배 이상일 때 그 문단)이다. 글자 크기를 모르면 화면 제목으로 보지 않는다.
  - **진짜 제목 고르기 (`eyebrow_title_replaced`, 2026-10-24)**: 화면 제목을 찾으면(그리고 `MAX_TITLE_CHARS` 이내면) 그것을 씬 `title`로 쓴다. 템플릿 선택(`steps` 제목 키워드, `checklist` 요약 제목)과 설명형 `hub`도 진짜 제목 기준이 된다. `section`은 위치상 첫 글(소제목)을 그대로 써서 강의 묶기는 바뀌지 않는다. `good_deck`, `bad_deck`은 소제목이 `SECTION n ·` 라벨이라 해당 없음(plan.json, scenes_input.json 바이트 동일).
  - **설명형 고침 (PPT 흐름, 라벨 제목과 줄여서 맞추기)**: (1) 제목이 번호·라벨뿐이면(`is_label_title`: `label_kind`, "01 · 정의"·"STEP 02 - 개요"처럼 순서 라벨 + 구분 기호 + 글, `SECTION n · 이름`) `explain_fanout`을 후보에서 빼고 `explain_lines` 등으로 보낸다(가운데 상자 hub 에 라벨을 쓰지 않음, 제목 자체는 그대로). (2) 원문이 설명형 한도에 하나도 안 맞고 classic 이 항목을 줄인 씬은, 줄인 글이 항목마다 원문 전체이거나 원문 맨 앞에서 구두점 앞까지의 온전한 조각(4자 이상, 끊긴 조각·조사로 끝나는 말 아님, `_trim_ok`)일 때만 그 글로 설명형을 만든다(`explainer_adjust: shorten_to_fit`, `shortened_keywords` 기록 유지). 뒤쪽 어절만 남긴 조각은 쓰지 않고 classic 으로 두며 이유 코드(`lines_too_long` 등)는 그대로다. 원문에 없는 말은 만들지 않는다. 장면 나누기는 하지 않는다(샘플 덱에서 합계 줄 수만 넘는 경우 0장).
  - **키워드 품질: 라벨과 손 글머리 (2026-10-26)**: 중간발표 PPT 2·3·5·7·9쪽에서 "첫 번째", "STEP 02", "현 상황" 같은 번호·소제목과 키워드 앞 "- "가 화면에 나왔다 (보고 기준, 원본 PPT는 서버에 없어 합성 슬라이드로 고정).
    - **라벨 대신 뒤 글 (`label_as_item_head`)**: 라벨만 있는 글(`label_kind`)은 항목 제목이 되지 않고, 바로 뒤 글이 라벨이 아닐 때 그 글이 제목(`kw_source`)이 된다. 열(카드) 배치는 맨 위 글과 그다음 글(같은 상자의 다음 문단 또는 아래 상자), 행 배치는 왼쪽 요소와 그 오른쪽 요소, 한 상자의 여러 문단은 라벨 문단과 다음 문단을 한 항목으로 묶고, 글머리는 라벨 글머리와 그 하위 글머리. 모두 라벨인 목록("문제", "원인", "해결")은 묶지 않는다. 라벨은 `source_text`에 그대로 남는다. 순서 라벨이 붙은 항목(`num_label`)은 `steps`의 번호 신호(`numbered_prefix`)로 센다. 열(카드) 배치에서 일반 라벨("현 상황")은 **모든 카드 제목이 라벨일 때만** 뒤 글로 바꾼다 (한 카드만 바뀌어 "내용 / 핵심 기능 / 추가 기능"처럼 어긋나지 않게, 2026-10-28). 순서 라벨("STEP 01")은 늘 바꾼다.
    - **손 글머리 기호 (`manual_bullet_removed`)**: 글머리 기능 없이 친 "- ", "• ", "· ", "■ " 등 기호와 뒤 공백을 문단 앞에서 뗀다 (`_MANUAL_BULLET`, 기호 뒤에 공백이 없으면 그대로: "-5% 할인"). 문단의 글머리 여부(`bullet`)는 바꾸지 않아 항목 나누기 규칙은 그대로다.
    - `good_deck`, `bad_deck`은 해당 없음 (classic, explainer 모두 `slides.json`, `plan.json`, `scenes_input.json` 바이트 동일). `GENERIC_LABELS`와 기호 목록은 실제 PPT로 늘려 갈 것.
  - plan.json: 슬라이드 `warnings`에 `{"code": "repeated_footer", "count": n}`, `{"code": "title_duplicate_removed", "count": n}`만 (본문·제목 글자 없음, 해당 없는 슬라이드와 덱은 키가 없어 `good_deck`, `bad_deck`의 plan.json, scenes_input.json은 바이트 동일). 상수는 plan `constants`에 넣지 않았다 (바이트 동일 유지).
  - **제외 뒤 항목이 1개 이하일 때** (모두 테스트로 고정, `tests/test_repeated_text.py`): 본문이 비면 건너뛰지 않고 제목만 있는 슬라이드와 같이 `section_title` 구분 씬이 된다 (제목이 인사말이면 기존대로 `greeting_only`). 항목 1개는 기존 규칙 그대로 `title_bullets`(글머리 1개), 마침표로 끝나는 한 문장이면 `big_statement`다. 푸터가 열 군집 하나를 차지하던 슬라이드는 푸터가 빠져 열이 3개 미만이 되면 행 배치로 읽혀 항목 1개가 될 수 있다 (나머지 요소는 `source_text`에 남는다).
  - **알려진 부작용 (아래 "폭 넓은 글 제외"로 처리)**: 제목이 빠지면 그 열의 다른 요소가 첫 항목이 된다. `api_adult`에서 슬라이드 전체 너비의 요약 문장·참고 줄(2, 3, 8, 9, 10번)이 가장 왼쪽 "열"의 첫 카드가 되었다 (예: "참고 — Zapier", "API를 알면"). 열 군집이 x만 보고 요소 폭을 보지 않는 기존 한계가 제목 뒤에 가려져 있던 것이 드러난 것이다. 10번은 항목 중 하나가 24자를 넘어 `checklist`에서 `cards`로 바뀌었다.
  - **전/후 실측 (2026-10-21, `api_adult.pptx` 10장, 로컬 전용, mock, `--dry-run` 비교)**: 13씬(`cards` 5, `title_bullets` 6, `section_title` 1, `checklist` 1) → 11씬(`cards` 6, `title_bullets` 4, `section_title` 1). 씬이 2개 줄어든 것은 슬라이드 2번과 8번이 푸터와 제목 때문에 항목 5개(3+2 두 씬)였다가 4개(한 씬)가 된 결과다. 그 밖에 `title_bullets`/`cards` 배정이 바뀐 씬이 있다 (씬 수와 항목 수가 바뀌어 연속 방지·번갈아 배정 결과가 달라진다). `repeated_footer` 6개 슬라이드(2, 3, 4, 7, 8, 9번; 5·6번은 표와 도형으로 건너뜀), `title_duplicate_removed` 7개 슬라이드. 모든 씬의 첫 항목이 푸터나 제목이 아니다. mock으로 끝까지 실행: 11씬, 강의 2개 372.6초, 변경된 씬 7개의 프레임(씬 시작 후 2초)에서 푸터와 제목 중복이 사라진 것을 눈으로 확인했다.
- **폭 넓은 글 제외 (`wide_text_to_source`, 2026-10-21)**: 열 배치(x 군집 3개 이상)에서 box 폭이 캔버스 폭의 **60% 이상**(`WIDE_TEXT_MIN_WIDTH_RATIO`)이고 글자 수가 **20자 이상**(`WIDE_TEXT_MIN_CHARS`)인 요소는 열이 아니다 (`is_wide_text`). 항목으로 만들지 않고 `extras`로 보내 `source_text`에만 남긴다 (대본 근거는 그대로, 키워드는 계속 원문의 부분 문자열). 열 배치가 아닌 곳(글머리, 한 요소 문단형, 행 배치)에는 적용하지 않는다. plan.json 슬라이드 `warnings`에 `{"code": "wide_text_to_source", "count": n}`만 (본문 없음, 해당 없는 슬라이드와 덱은 키가 없어 `good_deck`, `bad_deck`의 plan.json, scenes_input.json은 바이트 동일).
  - **기준 근거 (api_adult, 숫자)**: 문제 요소는 폭 86.7~89.3%, 35~57자 (15~22pt). 정상 열 요소 중 가장 넓은 것은 43.3%(슬라이드 4, 코드 상자), 보통 17~28%. 글자 수는 정상 쪽도 44~77자까지 있어 구분력이 없고, 글자 크기와 y 위치도 구분하지 못한다 (문제 요소가 열 위에도 아래에도 있음). 3열 이상 배치에서 정상 열 요소는 겹치지 않는 한 폭이 약 33%를 넘기 어려워 60%는 안전 쪽이다. 글자 수 20은 박스만 넓고 글이 짧은 요소("다음 장에서" 등)를 항목으로 남기기 위한 값이다. **샘플 한 개에 맞춘 약한 값**이다.
  - **라벨 열 표는 행 배치 (2026-10-30)**: 왼쪽 x 군집이 3개 이상이어도 맨 왼쪽 열의 글이 모두 순서 라벨("STEP 1", "STEP 2", …, 2개 이상)이면 카드가 아니라 행 배치로 읽는다 (예전에는 첫 카드 제목이 "STEP 1"이 되었다, main 에서도 같았던 문제). 행마다 라벨 오른쪽 글이 제목이 되고 `steps` 번호 신호가 된다.
  - **겹치는 열 합치기 (`_merge_overlapping_columns`, 2026-10-28)**: 왼쪽 x 군집이 3개 이상일 때, 서로 다른 군집의 두 요소가 가로로 좁은 쪽 폭의 `COLUMN_OVERLAP_RATIO` 50% 이상 겹치고 세로 간격이 `COLUMN_MAX_GAP` 100px 이내면 같은 열로 합친다 (가운데 정렬 카드 제목 + 왼쪽 정렬 내용 상자). 다른 군집 두 개 이상과 겹치는 요소(여러 열에 걸친 글)와 폭·높이를 모르는 요소는 근거로 쓰지 않는다. 합친 뒤 열이 3개 미만이면 행 배치로 읽는다. 경고 코드는 없다 (`good_deck`, `bad_deck` 결과 바이트 동일).
  - **제외 뒤 동작 (테스트로 고정, `tests/test_wide_text.py`)**: 제외한 요소를 뺀 나머지로 열 군집을 다시 판단한다. (1) 열이 3개 이상이면 열 배치 그대로이고 항목 수만 준다 (`checklist` 자격 판정은 줄어든 항목으로 다시: 10번은 24자 초과 문장이 빠져 `summary_title` `checklist`로 복원, 5개였던 슬라이드는 4개 한 씬으로). (2) 열이 2개 이하가 되면(열 3개로 읽힌 것이 넓은 문장 때문이었던 경우) 행 배치로 읽혀 항목 1개 `title_bullets`가 되고 나머지는 `source_text`에 남는다 (푸터 제외와 같은 동작). 이 경우 옛 규칙의 3개 카드(첫 카드가 문장)보다 화면 항목이 줄어든다. (3) 요소가 전부 넓은 글이면 아무것도 빼지 않는다 (옛 동작).
  - **전/후 실측 (2026-10-21, `api_adult.pptx`, 로컬 전용, mock, `--dry-run` 비교, 숫자만)**: 11씬(`cards` 6, `title_bullets` 4, `section_title` 1) → 10씬(`cards` 5, `title_bullets` 3, `section_title` 1, `checklist` 1). 슬라이드 2, 3, 8, 9, 10번에서 `wide_text_to_source` 1개씩. 2번 첫 항목 "데이터를 주고받는 창구" → "Application", 3번 "손님은 주방 안을 몰라도" → "클라이언트", 8번 "내 이름으로 요청을 보내고" → "그대로 붙여 넣지 않기", 9번 "참고 — Zapier" 제외로 4개 한 씬(씬 2개 → 1개), 10번 `cards`(4항목) → `checklist`(3항목). mock으로 끝까지 실행: 10씬, 강의 2개 339.0초, 바뀐 씬 6개의 프레임(씬 시작 후 2초)을 눈으로 확인했다. **남은 문제**: 3번 슬라이드의 화살표 위 글자("요청", "응답", 폭 3%)가 열로 읽혀 카드 항목이 되는 것은 이번 규칙의 대상이 아니다 (씬 3, 4의 "요청"). 제목을 글자 크기로 정하지 않은 점은 그대로다.
- `--max-scenes` 확인: `deck_to_video`는 real일 때 `max_scenes`를 `run_script_gen`에 그대로 넘기고(`--max-scenes 13` → script_gen에도 13, 테스트로 고정), mock일 때는 상한 없음(`None`)이다. plan의 `exceeds_script_gen_default_max`(씬 수 > 10)는 단독 `script_gen` CLI의 기본 상한 10과 비교한 **정보성 경고**이며 `deck_to_video` 실행을 막지 않는다 (deck 쪽 상한은 기본 12, real일 때만 적용).
- **오탐 확인 (샘플 3개, mock)**: `steps(title_keyword)`는 어느 덱에서도 걸리지 않았다. `checklist(summary_title)`는 good_deck 7번("오늘의 핵심 요약", 21자 3항목) 1건으로 맞는 사례다. 나쁜 덱 8번 "결론"은 문단형이라 `checklist_not_items`로 탈락했고, ch8 마지막 슬라이드는 항목이 24자를 넘어 `checklist_item_too_long`으로 탈락했다. `definition`(콜론 쌍), `big_statement`는 세 덱에서 걸린 슬라이드가 **없다**. 이 둘과 오탐 경계는 합성 슬라이드 테스트로만 확인했고, 샘플 PPT가 AI 가 만든 것이라 실제 PPT 로 다시 봐야 한다.

- source_text: 발표자 노트를 먼저, 슬라이드 설명을 뒤에 둔다. 분할된 씬에는 노트를 문장 단위로 순서대로 나눠 넣는다 (전체를 중복하지 않음).
- **실제 샘플 mock 실행 결과 (2026-10-18 그림 지원 후, 항목 수 일반화 전 기준은 아래 표 아래 메모)**

  | deck | 씬 | 건너뜀 | 주요 경고 |
  |------|----|--------|-----------|
  | good_deck (7장) | 7개 (D1b-2 이후: 표지가 첫 `section_title` 씬; 이후 글머리 수 3·4·3·4, `image_focus`(캡션 2), 3) | 5번 `table_slide` | 3번(7항목)은 4+3 씬 2개, 4번(4항목)은 씬 1개. 6번 그림(1200×700)은 쓸 만해서 `image_focus` 씬. 채우기·`overlap` 없음 |
  | bad_deck (8장) | 8개 (D1b-2 이후: 표지 `section_title`, 3번은 글머리 9개 → 3+3+3, 4번은 글머리 2개, 7번 `title_only`는 label `SECTION 4 · 결론`인 `section_title` 씬) | 5번 `complex_shapes`(11개, 경고), 6번 `table_slide` | 4번 그림(60×40)은 `image_too_small_side`(`image_not_usable` 1)라 건너뛰지 않고 텍스트 경로. 2번(문단)·8번(결론)은 문장 어구 3개 선택(`keywords_from_sentences`), 3번 `aux_item_keywords` 2개, 8번 인사 2문장 제거 |

  - 항목 수 일반화 전에는 good_deck 7씬(남는 항목을 문장 어구로 채움)이었고, ch8_12slides(로컬 전용)는 `overlap` 3건과 `too_few_items` 1건이 있었다. 지금은 모두 사라졌다.

  - 두 결과 모두 `script_gen` 입력 검증을 통과하고 `script_gen --llm mock`도 끝까지 성공한다. 예전에는 bad_deck의 마지막 씬(outro)에서 "정리하면 A, B, C 순서예요."가 50자를 넘어 mock이 실패했는데, 요약 문장이 50자를 넘으면 "정리하면 N가지를 짚었어요."로 바꾸도록 `template_script`를 고쳐 해결했다 (mock 한정, 진짜 LLM과 무관).
  - bad_deck 8번 결론 슬라이드의 section은 자기 제목 "결론"이다. 7번 "실제 사례"는 section이 되지 않고, 다음 씬의 section("결론")을 쓰는 구분 씬이 된다.
  - **D1b-2 전/후 실측 (mock, `--tts mock`, `lecture`까지)**: good_deck 6씬 215.0초 강의 1개 → 7씬 230.9초 1개. bad_deck 6씬 220.4초 1개 → 8씬 합계 244.2초 2개(192.7초 + 결론 구분 씬·결론 51.5초, `section_packing`). ch8_12slides(로컬) 11씬 합계 390.0초 2개 → 12씬 405.4초 2개(193.4 + 212.1). 늘어난 씬은 표지(10~18초)와 bad_deck의 구분 씬 1개다.

  - **D2-S 섹션별 theme 배정 실측 (mock, 숫자만)**: 섹션 번호 n → theme(씬 수). good_deck(7씬): 표지 burgundy(1), 1 burgundy(1), 2 teal(2), 3 navy(1), 4 orange(1), 5 burgundy(1). bad_deck(8씬): 표지 burgundy(1), 1 burgundy(1), 2 teal(3), 3 navy(1), 4 orange(2: 구분 씬 `SECTION 4 · 결론`과 결론 본문). ch8_12slides(로컬, 12씬): 표지 burgundy(1), 1 burgundy(1), 2 teal(1), 3 navy(1), 4 orange(1), 5 burgundy(1), 6 teal(2), 7 navy(1), 8 orange(2), 9 burgundy(1). 두 덱(good, bad)은 mock으로 대본 → 강의까지 끝나고(good 7씬 232.3초 1개, bad 8씬 244.2초 2개로 D2-S 이전과 같음) 섹션이 바뀔 때 색이 바뀌는 것을 씬별 한 장(씬 시작 후 6초) 스토리보드로 확인했다 (`tmp/c_check/d2s_storyboard_good_deck.png`, `..._bad_deck.png`). 템플릿 선택·씬 수·섹션 묶음은 바뀌지 않았다.
  - **S2 전/후 실측 (mock, `--tts mock`, `lecture`까지)**: good_deck 7씬 230.9초 강의 1개 → 7씬 232.3초 1개 (4번 `cards`→`steps`(arrow_signal, 카드 제목 "포장" 보존), 7번 `title_bullets`→`checklist`(summary_title)). bad_deck 8씬 244.2초 2개(192.7 + 51.5) → 변화 없음 (8번 "결론"은 문단형이라 `checklist_not_items`로 탈락). ch8_12slides(로컬) 12씬 → 12씬 변화 없음 (마지막 슬라이드는 항목이 24자를 넘어 `checklist_item_too_long`). 새 템플릿이 걸린 씬은 세 덱 합쳐 `checklist` 1씬뿐이고, `definition`·`big_statement`는 0씬이다. 화면은 합성 덱(`definition` 1씬, `big_statement` 1씬, `checklist` 1씬)을 같은 경로(변환 → 대본 mock → 강의)로 렌더해 프레임으로 확인했다 (강조 큐가 `checklist` 체크 표시, `definition` 용어 패널과 정의 막대, `big_statement` 밑줄로 그려진다). 연속 방지는 세 덱 모두 `split_alternate`만 작동했고 `swap_*`는 0건, 경고는 ch8의 `image_focus` 5연속(강한 신호) 1건뿐이다.

**그림 슬라이드 → `image_focus` 씬 (2026-10-18)**

- 건너뛰기 판정(`complex_shapes`, `table_slide`, `code_slide`) 뒤에 그림을 분류한다. 그림이 있다고 건너뛰지 않고, **쓸 만한 그림 1장**이 있으면 `image_focus` 씬 1개를 만든다 (제목만 있고 본문이 없는 슬라이드도 그림이 있으면 씬이 된다). 제목이 없으면(`no_title`) 건너뛴다.
- 쓸 만한 그림 (상수는 `plan.json`의 `constants.image`에 기록, `weak_criteria: true`): 허용 형식 png/jpg/jpeg/gif/webp, **짧은 변 ≥ 120px**(`IMAGE_MIN_SHORT_PX`), **슬라이드 면적 대비 표시 면적 ≥ 8%**(`IMAGE_MIN_AREA_RATIO`, `box`가 없으면 `display_size_emu`), 같은 바이트(sha256)가 **3장 이상의 슬라이드**에 나오면 로고로 보고 제외(`IMAGE_LOGO_MIN_SLIDES`). **이 값들은 샘플 한 개(ch8)에 맞춘 약한 기준이다** (짧은 변 기준을 200에서 120으로 낮춘 이유: 가로로 긴 다이어그램을 버리지 않기 위해).
- 제외 사유는 한 그림에 하나만 센다 (순서: 형식 → 파일 → 로고 → 짧은 변 → 면적). `plan.json`의 슬라이드별 `image`에 개수만 남는다: `pictures`, `usable`, `unsupported_image_format`, `image_file_missing`, `image_repeated_logo`, `image_too_small_side`, `image_too_small_area`. emf, wmf, bmp, tiff, svg 등 허용 형식 밖은 그림 없음으로 보고 슬라이드를 건너뛰지 않는다.
- **아이콘 그림 제외 (`image_icon_like`, 2026-10-26)**: 위 기준을 통과한 그림 중 표시 면적이 `IMAGE_ICON_MAX_AREA`(15%) 미만이고 가로세로 비(픽셀)가 `IMAGE_ICON_ASPECT`(0.8~1.25) 안인 그림이, 배경이 투명하거나(네 모서리 alpha 0) 같은 슬라이드에 그런 그림이 2장 이상이면 아이콘으로 보고 주인공 그림에서 뺀다 (중간발표 3·4쪽 장바구니·카메라 아이콘이 `image_focus`가 되던 문제, 보고 기준). 배경이 있는 작은 정사각형 그림 한 장은 사진일 수 있어 옛 동작. 사유 순서는 면적 다음, `image_not_usable` 합계에 들어가고, `image`의 `image_icon_like` 키는 **아이콘이 있을 때만** 쓴다 (기존 plan.json 바이트 유지). 아이콘이 빠진 슬라이드는 글 템플릿이 되고, 설명형에서는 아이콘 고르기가 항목마다 선 아이콘을 붙인다. 약한 기준이라 실제 PPT로 다시 맞출 것.
- 쓸 만한 그림이 여럿이면 표시 면적이 가장 큰 1장(동률이면 픽셀 수, 그다음 먼저 나온 것). 나머지는 `extra_images_dropped`(개수).
- 화면 요소: `e1` = 그림, `e2..` = 캡션 0~3개 (원문의 15자 이내 부분 문자열). 글머리/카드 슬라이드의 항목이 4개 이상이면 `pick_even`으로 3개만 캡션이 되고 나머지는 `source_text`에만 남는다 (`captions_trimmed`). 문단형 슬라이드는 캡션 0개, 그림만 있는 씬은 `bullets: []`와 `e1`만. 이 단계에서 LLM 은 쓰지 않는다. `source_text`는 노트 전체 + 모든 항목의 원문 (분할하지 않는다).
- 그림은 이 단계의 `<out>/media/`로 복사하고 `scenes_input.json`에는 `image: {"path": "media/<이름>"}` (JSON 기준 상대경로, 절대경로 없음)만 쓴다. 이후 단계도 같은 방식이다: `script_gen`은 `<out>/media/`, `lecture`는 `scenes/NN/media/`로 복사한다.
- 본문과 노트가 모두 없는 그림 씬(제목 제외)은 `image_without_text` 경고를 남기고 `target_chars`를 intro 100 / body 60 / outro 100으로 낮춘다 (실호출 결과로 조정할 값). 표지 title이 너무 길어 첫 씬에 합쳐져 `source_text`가 생긴 첫 씬은 보통 값을 쓴다.

**원본 슬라이드 그림 → `slide_image` 씬 (2026-10-30, ⑤, 렌더러 협의 완료)**

- 표·도형이 많아 다시 그리기 어려운 슬라이드(지금까지 `table_slide`, `complex_shapes`로 건너뛰던 것)를 Architecture 4.1의 original 모드로 살린다.
- **가져오기**: `pipeline.import_`가 그런 슬라이드(`slide_image_candidates`: 표가 있는데 2열 짧은 표·O/X 비교표가 아닌 것, `empty_shape_count` ≥ 10, 숨긴 슬라이드 제외)만 `media/slide_render.py`로 그린다. LibreOffice(임시 사용자 프로필, 숨긴 슬라이드 포함 PDF로 쪽 번호 = 슬라이드 번호, 쪽 수가 다르면 쓰지 않음) → `pdftoppm` 폭 1920 PNG `media/slide_NN.png`. 그 슬라이드의 `slides.json` 항목에만 `"slide_image"`가 붙는다. 설정 `slide_images`(환경 변수 `SLIDE_IMAGES`, 기본 켬)나 `--no-slide-images`로 끈다. 그리지 못하면 경고 한 줄이고 그 슬라이드는 예전처럼 건너뛴다. bad_deck 2장 약 1.3초. 서버에 맑은 고딕이 없어 나눔·Noto CJK로 대체되어 그려진다.
- **씬**: 그림 파일이 있으면 건너뛰지 않고 `slide_image` 씬 1개(`slide_image_table`, `slide_image_shapes`). 제목은 위치상 첫 글(없으면 예전처럼 `no_title`), 원본 그림이 e1, 제목 말고 한 문단짜리 짧은 글(2~15자)을 읽는 순서로 모아 `pick_even`으로 최대 3개가 e2..이고 그 box가 `regions`([x, y, w, h], 1920x1080 기준). 대본 근거는 노트 + 제목 말고 모든 글 + 표의 줄(`"칸 | 칸 | 칸."`). 대본 프롬프트는 그림 씬과 같다(그림 내용은 글로만 안다). 설명형에서도 그대로 둔다(`EXPLAINER_KEEP`).
- **계약**: `TEMPLATES`에 `slide_image`(0~3개, 그림 필수), `RENDERABLE` 14종(보호 테스트 `test_templates`의 기대값을 13 → 14로 늘림, 기존 13종 그대로). `regions`는 `templates.check_regions`로 `script_gen`(검사 후 `scenes.json`에 전달)과 `scene`(props `image` 다음 키)이 같이 검사한다.
- **렌더러** `renderer/src/layouts/SlideImage.tsx`: 원본 슬라이드를 여백 48px 안에 꽉 차게(제목은 그리지 않음, 원본에 있다). 항목 큐가 오면 그 영역만 밝게 두고 나머지를 어둡게 덮고(최대 0.55) 영역 둘레에 강조 테두리, 그 영역 쪽으로 최대 1.12배 확대(가장자리가 조금 잘린다). 잘못된 영역은 강조 없이 넘어간다. 자막을 입히면(`subtitles`) 그림을 자막 띠 윗변(y 968) 위까지만 그려 겹치지 않는다. 정지 화면 3장(강조 전, e2, e4)으로 확인했다(bad_deck 5번).
- 샘플 영향(그림 켬): good_deck 5번(3열 비교표)과 bad_deck 5번(도식)·6번(비교표)이 씬이 된다(good 7 → 8씬, bad 8 → 10씬). 테스트는 `conftest.py`가 `SLIDE_IMAGES=0`을 기본으로 둬서 기존 결과와 같고, `tests/test_slide_image.py`만 켜서 확인한다.

**경고 코드 (슬라이드별 `warnings`, 개수와 코드만, 본문 없음)**

| 코드 | 의미 |
|------|------|
| `complex_shapes` | 도형 수가 기준 이상이라 건너뜀 (`empty_shape_count`, `threshold`) |
| `greeting_removed`, `greeting_removed_notes` | 인사 문장을 뺀 개수 (슬라이드, 노트) |
| `aux_item_keywords` | 보조 항목 접두어가 붙은 항목이 키워드(캡션)가 된 개수 |
| `keywords_from_sentences` | 문단형에서 문장 어구로 키워드를 만든 개수와 `selected_by` |
| `split_scenes` | 항목이 5개 이상이라 씬을 나눈 씬 수 |
| `cover_image_ignored` | 표지 슬라이드의 그림을 쓰지 않고 버린 개수 |
| `cover_title_too_long` | 표지 title이 30자를 넘어 옛 동작(첫 본문 씬에 합침)으로 돌아감 (`chars`: 글자 수만) |
| `trailing_divider_skipped` | 끝에 오는 구분 슬라이드를 건너뜀 (슬라이드마다 `count` 1, plan 최상위에 합계). 건너뜀 사유 `no_text`, `greeting_only`, `cover_only`는 `reason`에 남는다 |
| `unsupported_image_format` | 허용 형식 밖 그림(emf, wmf, bmp, tiff, svg 등)의 개수. 이것만으로 건너뛰지 않는다 |
| `image_not_usable` | 파일 없음·로고·짧은 변·면적·아이콘 사유로 쓰지 않은 그림의 합계 (사유별 개수는 `image`) |
| `extra_images_dropped` | 쓸 만한 그림이 여럿일 때 버린 나머지 개수 |
| `captions_trimmed` | 항목이 4개 이상이라 캡션 3개만 쓰고 화면에 올리지 않은 항목의 개수 (대본 근거 `source_text`에는 남는다) |
| `image_without_text` | 본문과 노트가 모두 없는 그림 씬 (낮은 `target_chars`) |
| `repeated_footer` | 덱 전체에서 반복되는 푸터·쪽 번호 글 요소를 본문에서 뺀 개수 |
| `title_duplicate_removed` | 제목과 같거나 제목 앞부분인 본문 문단을 뺀 개수 |
| `table_to_items` | 2열 짧은 표(내용 2~12줄, 칸 30자 이내, 표 1개)를 줄마다 항목으로 바꾼 줄 수. 첫 줄은 열 이름으로 보고 화면에서 뺀다. "이름 · 값"이 한 줄이라도 15자를 넘으면 표 전체를 이름만 화면에 쓴다. 열 이름, 표 밖의 글, 줄 전체("이름: 값")는 `source_text`에 남는다. 그 밖의 표는 O/X 비교표(`table_compare`)가 아니면 `table_slide`로 건너뜀 |
| `table_compare` | O/X 비교표(첫 줄 열 이름 2~4개, 맨 왼쪽 칸은 비어도 됨, 첫 열 행 이름 2~4개, 나머지 칸은 모두 O/X/빈칸 표시 `COMPARE_MARKS`, 표시가 하나 이상)를 행 이름 항목으로 바꾼 줄 수. 칸 원문은 "행 이름: 열1 O, 열2 X."로 `source_text`에. 설명형(`--style explainer`)에서는 `explain_table`(columns, cells)이 첫 후보다. 흐름 B의 PPT 내보내기가 만든 표(✓, ✕, 빈칸)도 다시 올리면 `explain_table`이 된다 |
| `table_text` | 설명형(`--style explainer`)만 (2026-11-20). O/X 비교표가 아닌 글 칸 표(첫 줄 열 이름, 첫 열 행 이름, 열 이름·행 이름 30자 이내, 표 1개)가 `explain_table` 글 칸 한도(`table_text_step`)에 들어가면 행 이름을 항목으로, 칸 글을 `texts`로 표 화면에 올린 줄 수. 칸 원문은 "행 이름: 열1 값1, 열2 값2."(빈칸 "-")로 `source_text`에. 한도를 넘는 표는 전처럼 원본 슬라이드 그림(`slide_image_table`)이고, classic 은 이 경로를 쓰지 않는다 |
| `empty_items` | 원문 설명이 빈 항목 수 (2026-10-30, PR #66 요청). 카드(열)·행 배치 항목 중 제목 말고 설명(글자 2개 이상이나 숫자. "85%"처럼 숫자뿐인 값도 설명이다)이 없고(순서 라벨 "STEP 01", 일반 소제목 낱말은 설명으로 치지 않음) 노트에도 그 항목 낱말이 없는 것. 같은 슬라이드에 설명이 있는 항목이 하나도 없으면(짧은 목록) 표시하지 않는다. 씬에 `empty_items`(그 씬 `bullets` 번호, 0부터)를 **있을 때만** 붙이고, `script_gen`이 키워드 목록의 그 항목에만 `items:empty` 표시("원문 설명 없음: 이름만 말하고 내용을 지어내지 않습니다")를 단다. 프롬프트에만 쓰고 `scenes.json`에는 넘기지 않는다. 빈 항목이 없으면 프롬프트는 예전과 글자까지 같다 |
| `empty_divider_short` | 원문(노트)이 없는 구분 씬(`section_title`, 표지 제외)의 `target_chars`를 60 대신 `SECTION_TITLE_EMPTY_TARGET_CHARS` 35(한 문장)로 줄인 경우 1 (2026-10-30, PR #66 "제목만 있고 내용이 없는 '남은 과업'"). 제목 하나로 두 문장을 채우다 내용을 지어내지 않게 한다. 제목만 있는 슬라이드를 구분 씬으로 만드는 규칙(D1b-2)은 그대로다. bad_deck 7번 "실제 사례"가 해당되어 그 씬의 `target_chars`(60 → 35)와 mock 대본만 바뀐다 |
| `repeated_title`, `title_with_subtitle` | 서로 다른 슬라이드의 씬이 같은 제목으로 연달아 나올 때 (2026-10-30, PR #66 요청: G1·G3 원인). 묶음의 슬라이드마다 서로 다른 부제(`subtitle_to_source`)가 있고 "제목 · 부제"가 `MAX_TITLE_CHARS`와 설명형 제목 한 줄에 들어가면 씬 제목을 "제목 · 부제"로 바꾸고 각 슬라이드에 `title_with_subtitle`(섹션은 그대로라 한 주제 아래 소주제가 된다). 아니면 둘째 슬라이드부터 `repeated_title`만 남긴다(대본은 `context` same_title로 이어지는 장면으로 다룬다). 한 슬라이드가 나뉜 씬, 구분 씬, 표지는 대상이 아니다 |
| `notes_split_by_items` | 슬라이드가 씬 여러 개로 나뉠 때 노트 문장을 개수로 고르게 나누지 않고, 그 문장이 말하는 항목(그 씬에만 있는 낱말)이 있는 씬으로 보낸 경우 씬 수 (2026-10-26). 순서는 지킨다: 앞 씬으로 돌아가지 않고 항목을 언급하지 않는 문장은 앞 문장과 같은 씬. 어떤 문장도 항목을 언급하지 않거나 결과가 옛 동작과 같으면 옛 동작이고 경고도 없다 |
| `subtitle_to_source` | 제목 바로 아래 부제 한 줄(글머리 없는 한 문단, `SUBTITLE_MAX_CHARS` 40자 이하, 제목 아래 끝과 간격 `SUBTITLE_MAX_GAP` 40px 이내, 글자가 제목의 `SUBTITLE_FONT_RATIO` 0.7배 이하, 같은 줄에 다른 요소 없음, 부제를 빼도 본문 요소 `SUBTITLE_MIN_REST` 2개 이상)을 화면 항목에서 빼고 `source_text` 맨 앞에 둔 경우 1. 진짜 제목을 고른 슬라이드(`eyebrow_title_replaced`)와 표 슬라이드에는 적용하지 않는다 (2026-10-28) |
| `slide_image_table`, `slide_image_shapes` | 건너뛰던 표·도형 슬라이드를 원본 슬라이드 그림 씬(`slide_image`)으로 만든 경우 1 |
| `heading_box_merged` | 위아래로 쌓인 배치에서 소제목(한 문단)과 바로 아래 내용 상자(세로 간격 `HEADING_BOX_MAX_GAP` 40px 이내, 가로로 겹침, 소제목 글자가 상자의 가장 큰 글자의 `HEADING_BOX_FONT_RATIO` 1.15배 이상)를 한 항목으로 묶은 수. 키워드는 소제목(앞의 순서 라벨 "첫 번째." 등은 떼고 `num_label`로 남김), 상자 문단은 `source_text`. 묶이지 않는 여러 문단 상자는 첫 문단만 제목 후보 (2026-10-28) |
| `label_as_item_head` | 라벨만 있는 글("첫 번째", "STEP 02", "현 상황") 대신 바로 뒤 글을 항목 제목으로 쓴 항목 수 |
| `manual_bullet_removed` | 손으로 친 글머리 기호("- ", "• ")를 문단 앞에서 뗀 개수 |
| `eyebrow_title_replaced` | 작은 소제목 아래의 화면 제목(`screen_title`)을 씬 `title`로 쓴 경우 1 (`section`은 소제목 그대로) |
| `wide_text_to_source` | 열 배치에서 폭이 넓고 긴 글을 항목으로 만들지 않고 `source_text`에만 남긴 요소 수 |

plan 전체 수준 경고: `exceeds_script_gen_default_max`, `single_scene_is_intro_only`.

**ch8_12slides 로컬 확인 (mock, 숫자만, 출력은 `tmp/`)**: 슬라이드 12장 → 씬 11개 (`image_focus` 6개: 3·4·5·6·7·10번, `title_bullets` 5개). 1번은 표지(그림 2장 무시), 2번은 `complex_shapes`로 건너뜀, 9번은 `image_too_small_side`, 11번은 `image_too_small_area`로 그림 제외(둘 다 텍스트 경로, 11번은 씬 2개). `captions_trimmed`는 4번(1개)과 6번(2개)에서 발생 (캡션 수: 3번 1개, 4~7·10번 3개). `script_gen --llm mock`은 11씬 모두 통과.

**알려진 한계 (11-4)**

- (a) 문단형 슬라이드의 키워드는 규칙만으로는 문장 조각이 되어 어색하다 (예: 끝이 조사로 끝남). LLM 번호 고르기는 가짜 provider로만 시험했고 실제 호출로는 확인하지 않았다.
- (b) 글머리가 1개뿐인 씬은 화면이 비어 보일 수 있다 (템플릿 디자인 몫). `code_slide` 기준은 임시값이다.
- (c) skip 기준(`empty_shape_count` ≥ 10)은 샘플 두 개에 맞춘 값이라 실제 PPT로 확인이 필요하다.
- (d) 그림 자격 기준(짧은 변 120px, 면적 8%, 로고 3장)은 샘플 한 개(ch8)에 맞춘 약한 값이다. 로고(반복) 규칙은 ch8에 반복 그림이 없어 합성 테스트로만 확인했다. 확대·잘림(crop)은 반영하지 않고 표시 크기만 쓴다.
- (e) `image_focus` 씬에서 코드도 LLM 도 그림의 내용을 보지 못한다 (비전은 범위 밖). 캡션은 슬라이드 글에서만 뽑으므로 그림 속 글자나 도형은 화면 요소가 되지 못한다.

### 11-5. 한 줄 명령 `deck_to_video` (`server/pipeline/deck_to_video.py`, 2026-10-21)

`python -m pipeline.deck_to_video <pptx> --out <폴더> [--llm mock|real] [--tts mock|real] [--voice ID] [--max-scenes N] [--max-lectures N] [--max-chars N] [--allow-length-warning] [--yes] [--dry-run]`

핵심은 라이브러리 함수 `run_deck_to_video(pptx_path, out_dir, *, llm_mode, tts_mode, voice, max_scenes, max_lectures, max_chars, allow_length_warning, yes, dry_run, confirm, on_progress, say, llm, tts, render, probe, concat, settings) -> dict`이고 CLI(`main`)는 인자를 넘기고 종료 코드를 정하는 얇은 껍데기다. 웹 API는 이 함수를 그대로 부른다. 기존 단계 모듈, 렌더러, `script.md`, `core/config.py`는 수정하지 않았다 (설정 필드 하나는 `DeckSettings(Settings)` 하위 클래스로 추가).

#### 실행 흐름

```
인자 확인 → (PPTX 해시, --out 확인) → provider 만들기(호출 없음) → status.json 생성
→ ① import      import_pptx                      → 1_import/slides.json (+ media/)
→ ② scenes      run_slides_to_scenes (규칙 기반)   → 2_scenes/scenes_input.json, plan.json
→ [예상 호출 계산 · --dry-run 이면 여기서 종료 · 상한 검사 · real 확인]
→ ③ script      run_script_gen                    → 3_script/scenes.json, result.json
→ ④ lecture     run_lecture (음성 + 렌더 + 조립)    → 4_lecture/lecture_N.mp4, lectures.json
→ deck_result.json
```

- 각 단계는 기존 함수를 그대로 부른다. ②는 **항상 규칙 기반**(`llm=None`)이다: `--llm real`은 ③ 대본 생성에만 쓰이므로 예상 호출이 "씬 수"로 정해진다 (11-4의 LLM 후보 고르기는 쓰지 않는다).
- ①②는 로컬 계산이라 무료이고, 씬 수가 있어야 예상 호출을 계산할 수 있어 확인 **전에** 돌린다. 외부 호출은 ③④에서만 일어난다.
- 단계가 실패하면 그 단계를 `failed`로 기록하고 예외를 올려 나머지는 실행하지 않는다. 대본 실패는 기존 `ScriptGenError` 메시지가 그대로 나온다.
- 이어 하기: 같은 `--out`으로 다시 실행하면 `state == done`이고 `inputs_key`가 같고 산출물 파일이 있는 단계는 재사용한다 (`reused: true`, 호출 0회). `inputs_key`는 PPTX 해시와 단계 인자(③: llm 모드·모델·`--allow-length-warning`, ④: tts 모드·보이스)로 만든 짧은 해시라, 인자를 바꾸면 그 단계부터 다시 돈다. 다시 도는 ①②③ 폴더는 지우고 새로 만들고, ④ `4_lecture`는 TTS·렌더 캐시가 있어 지우지 않는다 (캐시는 기존 방식 그대로: TTS는 `tmp/tts_cache`, 클립은 지문).
- 입력 PPTX 해시(sha256)가 `status.json`과 다르면 거절하고 새 `--out`을 쓰라고 안내한다 (`input_mismatch`). 비어 있지 않은데 `status.json`이 없는 폴더도 거절한다 (`out_not_empty`).

#### 안전 규칙

| 규칙 | 동작 |
|------|------|
| 기본은 전부 mock | `--llm`, `--tts` 기본 mock. real은 명시해야만 켜진다 |
| `--tts real`은 `--voice` 필수 | 없거나 `mock`이면 **단계 시작 전에** 종료 (출력 폴더도 만들지 않음, `voice_required`) |
| real 확인 | real이 하나라도 켜지면 호출 전에 예상 호출을 출력하고 y/N을 묻는다. `--yes`가 있으면 묻지 않는다. 비대화형(stdin이 터미널이 아님)이면 `--yes` 없이는 종료(`confirm_required`, 호출 0회). 거절하면 종료 코드 2(`user_aborted`, 호출 0회) |
| 예상 호출 | Claude: 대본이 필요한 씬 수 = 호출 수, 재요청 포함 최대 2배, 모델 이름. ElevenLabs: **씬 `target_chars` 합계의 근사**(실제 대본은 ±10%)와 남은 한도 대비 비율(환경변수 `ELEVENLABS_REMAINING_CHARS`가 있을 때만, 예: "약 1,330자, 남은 한도의 약 15%"). 무료 플랜은 글자 = 크레딧이라 달러는 기본으로 보이지 않고, `ELEVENLABS_PRICE_PER_1K_CHARS`(USD)를 설정했을 때만 "약 $N 추정"을 덧붙인다 |
| 상한 (real일 때) | `--max-scenes` 기본 12 (넘으면 `max_scenes_exceeded`), `--max-chars` 기본 2500 (real TTS일 때만, 넘으면 `max_chars_exceeded`), `--max-lectures` 기본 없음 (글자 수로 추정한 강의 수가 넘으면 `max_lectures_exceeded`). 모두 호출 전에 종료한다 |
| 저작권 | real 확인에 "PPT 내용이 외부 API(Anthropic, ElevenLabs)로 전송됩니다. 저작권 자료가 아닌지 확인하세요" 한 줄을 포함한다 (`--yes`여도 출력) |
| 키 | 어디에도 출력·기록하지 않는다. 알려진 예외 메시지만 출력하고(기존 규칙), 한 번 더 키 값을 `***`로 가리며, 모르는 예외는 클래스 이름만 출력한다 |
| `--dry-run` | ①②만 돌려 씬 목록(템플릿, 섹션, 목표 글자 수)과 예상 호출·상한 초과 여부를 보여 준다. provider를 만들지 않고 대본·음성·렌더를 하지 않는다. 외부 호출 0회. 결과 파일(`deck_result.json`)은 만들지 않는다 |

종료 코드: 성공 0, 사용자 중단(확인 거절, 비대화형) 2, 그 밖의 실패 1 (인자 오류, 상한 초과, 단계 실패 포함). argparse의 사용법 오류도 2다.

#### `status.json` (웹이 폴링한다. 키 이름 고정)

단계마다 원자적으로 갱신한다 (같은 폴더에 `status.json.tmp`를 쓴 뒤 `os.replace`). 대본·본문·키·절대경로를 넣지 않는다.

| 키 | 값 |
|----|----|
| `version` | 1 |
| `input_sha256` | 입력 PPTX의 sha256 (이어 하기 판정) |
| `input_name` | 입력 파일 이름(경로 없음) |
| `stage` | 지금 또는 마지막으로 다룬 단계: `import` \| `scenes` \| `script` \| `lecture` |
| `state` | 전체 상태: `pending` \| `running` \| `done` \| `failed` (실패가 하나라도 있으면 `failed`, 실행 중이면 `running`, 넷 다 끝나면 `done`) |
| `updated_at` | UTC ISO 시각 |
| `stages.<단계>` | 아래 키. 단계 이름은 `import`, `scenes`, `script`, `lecture` (폴더 `1_import`, `2_scenes`, `3_script`, `4_lecture`) |

`stages.<단계>`의 키:

| 키 | 값 |
|----|----|
| `state` | `pending` \| `running` \| `done` \| `failed` |
| `started_at`, `finished_at` | UTC ISO 시각 (없으면 `null`) |
| `scene_count` | 씬 수 (`import`는 `null`) |
| `warning_count` | 경고 개수: `scenes` = 변환 경고 항목 수(슬라이드별 경고 + 전체 경고), `script` = 길이 경고로 통과한 씬 수, `lecture` = 강의 경고 수, `import` = 0 |
| `error` | 실패 시 짧은 식별자, 아니면 `null`. `script_gen_failed`, `script_input_invalid`, `slides_input_invalid`, `scene_input_invalid`, `render_failed`, `concat_failed`, `tts_failed`, `llm_failed`, `max_scenes_exceeded`, `max_chars_exceeded`, `max_lectures_exceeded`, `confirm_required`, `user_aborted`, `unexpected_error` 등. 확인·상한으로 멈춘 경우는 `script` 단계에 기록한다 |
| `inputs_key` | 이 단계 입력(PPTX 해시 + 단계 인자)의 짧은 해시 (재사용 판정) |
| `reused` | 이번 실행이 이전 결과를 재사용했으면 `true` |

`--dry-run`은 ①②를 `done`으로 두고 전체 `state`는 `pending`이다.

#### `deck_result.json` (성공했을 때만. 본문 없음, 경로는 `--out` 기준 상대경로)

| 키 | 내용 |
|----|------|
| `version` | 1 |
| `input` | `name`(파일 이름), `sha256` |
| `stages.import` | `slide_count` |
| `stages.scenes` | `scene_count`, `skipped_slides`(건너뛴 슬라이드 수), `skipped_reasons`(사유 코드 → 개수), `warning_count`, `warnings`(경고 코드 → 개수), `templates`(템플릿 → 씬 수), `themes`(팔레트 ID → 씬 수) |
| `stages.script` | `scene_count`, `length_warning_scenes`(`--allow-length-warning`으로 통과한 씬 수, 숫자), `allow_length_warning`, `model` |
| `stages.lecture` | `lecture_count`, `warning_count` |
| `lectures[]` | `file`, `duration_sec`, `scenes[]`(`scene` 번호, `template`, `duration_sec`), `sections`(섹션 이름 목록), `warning_count` |
| `total_duration_sec` | 씬 길이 합 |
| `models` | `llm`(모델 ID 또는 `mock`), `tts`(`mock`\|`real`), `voice_id` (키 아님) |
| `calls` | `llm`, `tts` 각각 `mode`, `requests`(이번 실행에서 provider를 부른 횟수), `cache_hits`, `external_calls`(real일 때 `requests - cache_hits`, mock은 0). 재사용한 단계의 호출은 세지 않는다 |
| `reused_stages` | 재사용한 단계 이름 |
| `elapsed_sec` | 이번 실행 소요 시간 |

섹션 이름은 슬라이드 제목에서 온 짧은 문자열이라 들어 있다. 대본, 글머리, 원문, 씬 제목, 키, 절대경로는 없다 (테스트가 확인한다). 같은 내용을 터미널에도 사람이 읽기 좋게 마지막에 출력한다 (영상 경로 포함).

#### 한계

- 예상 호출의 글자 수와 강의 수는 근사다 (대본 길이는 목표의 ±10%, 강의 수는 글자당 음성 시간 0.135초/mock 0.18초로 추정).
- ②는 규칙 기반만 쓴다. 문단형 슬라이드의 키워드를 LLM 번호 고르기로 개선하려면 별도 결정이 필요하다 (11-4 한계 (a)).
- 강의 단계의 진행은 씬 렌더가 끝날 때마다 `on_progress("lecture", "running", {"scene", "scene_count"})`로만 알려 준다 (`status.json`에는 단계 단위만).
- `4_lecture/lectures.json`(기존 `run_lecture` 산출물)에는 입력 경로가 절대경로로 들어 있다. `deck_result.json`에는 없다.
- real 실행(`--llm real`, `--tts real`)은 이 명령으로 아직 한 번도 돌리지 않았다. 가짜 provider로만 시험했다.

---

**슬라이드 시간표 `slide_timeline.json` (2026-10-26, `server/pipeline/slide_timeline.py`)**

- `deck_to_video`가 `deck_result.json`을 쓴 뒤 `--out` 폴더에 쓴다. 2단계 `plan.json`(슬라이드 → 씬 순번)과 4단계 `lectures.json`(씬 → 강의 파일, `scene_boundaries`의 강의 안 시작·끝 초)을 합친다. 만들지 못해도 영상 결과는 실패가 아니다(경고 한 줄). 이미 만든 결과 폴더에는 `python -m pipeline.slide_timeline <--out 폴더>`로 다시 만든다(외부 호출 없음).
- `slides[]`: 슬라이드마다 `status` `shown`(그 슬라이드 씬들의 `times`: `lecture`(결과 폴더 기준 경로), `scene`, `start`, `end`), `merged`(쌓아 보여 주기 `build_step`은 `into_slide`와 그 슬라이드의 시각, 길어서 씬이 되지 못한 표지는 `into_scene: 1`과 첫 씬 시각), `skipped`(`reason`). 쌓아 보여 주기의 대상 슬라이드는 `plan.json` 슬라이드 항목의 `merged_into`에 남는다(그 슬라이드에만 있는 키).
- `chapters[]`: 강의 파일마다 `"mm:ss 제목 (슬라이드 n)"` 줄 목록(1시간 넘으면 `h:mm:ss`). 한 슬라이드가 나뉜 씬은 챕터 하나다. 유튜브·Udemy 챕터나 수정 기능(③)에서 장면을 원본 슬라이드로 찾을 때 쓴다.

### 11-6. 웹 API (`server/api/`, 2026-10-21)

**기본은 인증이 없는 데모 서버다**(로그인은 `AUTH_REQUIRED`를 켰을 때만, 아래 "로그인"). 업로드한 사람이 서버의 CPU와 디스크를 쓴다. 안전은 "항상 mock", 크기·슬라이드·속도 상한, 경로 검증으로 지키고, 사용자 구분은 하지 않는다. 기존 파이프라인 모듈과 `renderer/`는 수정하지 않았다 (웹 화면 PR에서 `src/`를 새로 만들었다) (`run_deck_to_video`를 그대로 부른다).

#### 실행

```bash
cd server
.venv/bin/pip install -e '.[dev]'                 # python-multipart, httpx 포함 (처음 한 번)
.venv/bin/python -m api.serve                      # API_HOST:API_PORT (기본 127.0.0.1:8000), 프로세스 하나
.venv/bin/python -m api.cleanup                    # 오래된 작업 목록만 (dry-run). 지우려면 --apply
```

```bash
curl -s -F "file=@samples/good_deck.pptx" localhost:8000/api/jobs        # {"job_id": "...", "state": "pending"}
curl -s localhost:8000/api/jobs/<job_id>                                  # 상태 폴링
curl -s -o out.mp4 localhost:8000/api/jobs/<job_id>/lectures/1/video      # 영상 (Range 지원)
```

#### 환경변수 (서버 환경 또는 루트 `.env`. API 키는 `ApiSettings`가 읽지 않고, `real-estimate`와 `real-approve`가 모든 검사를 통과한 뒤에만 읽는다)

| 변수 | 기본 | 설명 |
|------|------|------|
| `API_HOST`, `API_PORT` | `127.0.0.1`, `8000` | 외부에 열기 전에 아래 "외부 공개" 참고 |
| `JOBS_DIR` | `tmp/jobs` | 작업 폴더 루트 (상대경로는 저장소 루트 기준) |
| `MAX_RUNNING_JOBS` | `1` | 동시 실행 상한. 가득 차면 새 작업은 429 `busy` (큐 없음) |
| `MAX_STORED_JOBS` | `100` | 저장된 작업이 이 수 이상이면 새 작업 503 `storage_full` (자동 삭제 없음) |
| `MAX_UPLOAD_MB` | `30` | 업로드 크기 상한 |
| `MAX_UNZIPPED_MB` | `200` | PPTX를 풀었을 때 총 크기 상한 (zip bomb) |
| `MAX_SLIDES` | `60` | 슬라이드 수 상한 |
| `UPLOAD_RATE_PER_MIN` | `5` | IP당 분당 업로드 시도 (실패 포함, 0이면 끔) |
| `EDIT_RATE_PER_MIN` | `30` | IP당 분당 목차 승인·목차 저장·분량 바꾸기 (업로드 한도와 따로 센다, 0이면 끔) |
| `RENDER_TIMEOUT_SEC`, `CONCAT_TIMEOUT_SEC` | `600`, `300` | 장면 렌더(Remotion)와 합치기·ffprobe(ffmpeg) 제한 시간(초). 넘기면 자식 프로세스까지 죽이고 `RenderError`/`ConcatError`로 실패한다. 0이면 제한 없음 (`core/config.py` 설정) |
| `CORS_ORIGINS` | `http://localhost:3007,http://localhost:3008` | 쉼표 구분. `*`가 들어 있으면 서버가 시작되지 않는다 |
| `WEB_ALLOW_REAL`, `WEB_ADMIN_TOKEN` | 꺼짐, 없음 | **둘 다 있어야** 진짜 실행(`real-estimate`, `real-approve`: 흐름 B는 승인 전 목차, 흐름 A는 끝난 mock PPT 작업)이 열린다. `WEB_REAL_AUTO`가 꺼져 있으면 다른 모든 경로(PPT 업로드, 기존 `approve`)는 값과 무관하게 계속 mock (아래) |
| `WEB_OUTLINE_AI` | 꺼짐 | 문서 흐름의 목차를 Claude로 만든다 (`doc_flow.ai_outline`). **`WEB_REAL_AUTO`가 켜진 서버에서만** 쓰이고 꺼져 있으면 목차·응답·호출이 예전과 같다(규칙 목차, 호출 0회). 키는 기존 `real_run.load_real_settings` 경로로만 읽고 없으면 규칙 목차(알림 없음). 입력이 `LLM_OUTLINE_MAX_INPUT_CHARS`를 넘으면 호출 전에 멈추고, 호출 실패·형식 오류면 작업을 실패시키지 않고 규칙 목차로 대신하며 목차 화면의 "알아 두세요"에 한 줄 알린다(job.json `outline_ai_fallback`). 호출 사용량은 `ClaudeLLM`이 기존 `cost_log`에 남긴다. 프롬프트(`prompts/outline.md`)는 그대로다 |
| `WEB_REAL_AUTO`, `REAL_DAILY_JOBS` | 꺼짐, `15` | **웹 공개 데모용 자동 진짜 실행** (아래 "웹의 자동 진짜 실행"). `WEB_ALLOW_REAL`과 `WEB_ADMIN_TOKEN`(내부 해시 키)도 있어야 켜진다. 요청 본문·쿼리로는 켤 수 없다. `REAL_DAILY_JOBS`는 하루 진짜 실행 시작 횟수 상한(자동 모드일 때만 센다) |
| `REAL_MAX_SCENES`, `REAL_MAX_CHARS` | `12`, `2500` | 진짜 실행 한 번의 씬 수·ElevenLabs 예상 글자 상한 (파이프라인 기본값과 같다. 요청에서 못 바꾼다) |
| `REAL_ESTIMATE_TIMEOUT_SEC` | `90` | 흐름 A 예상 계산(LibreOffice 포함)의 제한 시간(초). 넘으면 504 `estimate_timeout`(호출 0회) |
| `REAL_DAILY_CHARS` | `6000` | 서버 하루(Asia/Seoul) 누적 글자 상한. 예상 글자의 110%를 예약으로 센다 |
| `REAL_EDIT_MAX_CHARS`, `REAL_EDIT_MAX_COUNT` | `600`, `5` | 진짜 음성 영상의 대본 수정(`WEB_REAL_AUTO`가 켜진 서버만) 한 번에 새로 부를 음성 글자 상한과 한 작업의 수정 횟수 상한. 하루 시작 횟수에는 세지 않는다 |
| `REAL_STORAGE_DIR` | `<저장소>/storage/real` | 하루 카운터 파일(`usage-YYYY-MM-DD.json`)과 웹에서 정한 달 예산(`usage_budget.json`). 작업 폴더 밖 (`storage/`는 `.gitignore`) |
| `USAGE_MONTHLY_BUDGET_KRW` | `0` (없음) | 이번 달 추정 비용 상한(원). 닿으면 새 진짜 실행을 `estimate_exceeded`(`monthly_budget_exceeded`)로 거절한다. **`usage_budget.json`이 있으면 그 값이 먼저다** (웹에서 0을 저장하면 이 값이 있어도 제한 없음. 파일을 지우면 이 값으로 돌아온다. 깨진 파일은 무시하고 로그에 경고) |

#### 엔드포인트

| Method | Path | 설명 |
|--------|------|------|
| POST | `/api/jobs` | multipart, 필드 `file` 하나(.pptx). 검증 후 `202 {job_id, state: "pending"}`. 다른 필드·쿼리는 400 `unsupported_param` |
| GET | `/api/jobs/{job_id}` | `job_id, name, created_at, kind, state, stage, updated_at, stages{...}, mode, progress?(실행 중 씬 번호), result?(done일 때)` (`mode`: 직접 올린 작업은 `mock`, 예시는 `example`) |
| GET | `/api/jobs/{job_id}/lectures/{n}/video` | 완성된 강의 mp4 (n은 1부터). Range 요청은 206, 범위 밖은 416 |
| GET | `/api/jobs` | 작업 전부(최근 순, 상한 없음, 2026-11-25. 예전 최근 20개) + 등록된 예시 전부: `job_id, name, state, kind, mode(mock|real|example), flow, created_at, updated_at` |
| GET | `/api/health` | `{ok, running}` |
| GET | `/api/usage?month=YYYY-MM` | 그 달 사용량·추정 비용·예산 (`usage_report.report`, 없으면 이번 달). `budget`은 `krw`, `ratio`, `warn_ratio`, `exceeded`, `source`(`web`·`env`), `updated_at`, `updated_by`. 로그인이 켜진 서버는 관리자만 |
| POST | `/api/usage/budget` | JSON `{"krw": 정수}` (0~1,000,000,000, 0 = 제한 없음. 1KB 넘으면 413, 다른 값·키는 `bad_request`). `usage_budget.json`에 저장하고 이번 달 `GET /api/usage`와 같은 응답을 준다. 재시작 없이 바로 적용. 권한은 GET과 같다 |
| GET | `/api/config` | `mode: "mock"`, `real_allowed`(`WEB_ALLOW_REAL`과 토큰이 모두 설정됐는지만. 값은 노출 안 함), `max_upload_mb`, `max_slides`, `max_running_jobs`, `upload_rate_per_min`, `extensions`, `busy` (키·경로·토큰 없음) |

오류는 항상 `{"error": 코드, "message": 짧은 고정 문장}`: `bad_form`, `unsupported_param`, `missing_file`, `bad_extension`, `not_a_pptx`(400), `file_too_large`, `zip_too_large`, `too_many_slides`(413), `busy`, `rate_limited`(429), `storage_full`(503), `job_not_found`, `lecture_not_found`(404), `internal_error`(500). `/docs`, `/openapi.json`은 꺼 두었다.

`result`는 `deck_result.json`에서 숫자·코드만 골라 만든다: `slide_count, scene_count, skipped_slides, warning_count, templates, themes, lecture_count, total_duration_sec, mode, elapsed_sec, lectures[{n, duration_sec, scene_count, section_count, templates, warning_count, video_url}]`. **섹션 이름(= 슬라이드 제목)은 처음엔 뺐다가 웹 화면(강의 제목 표시) 때문에 `lectures[].sections`로 추가했다** (아래 "응답 키 변경").

#### 응답 키 변경 (웹 화면 PR, 2026-10-21)

| 위치 | 변경 | 이유 |
|------|------|------|
| `GET /api/jobs` 항목, `GET /api/jobs/{id}` | `kind` 추가: `"upload"`(직접 올림) \| `"example"`(등록한 예시) | 화면이 예시에 "웹이 만든 것이 아님" 배지를 붙이고 목록을 나누려고 |
| `GET /api/jobs/{id}` | 예시는 `mode: "example"` (직접 올린 것은 그대로 `"mock"`) | 서버가 돌린 작업이 아닌데 `mock`으로 보이면 오해를 부른다. 음성이 진짜인지는 `result.mode.tts`가 말해 준다 |
| `result.lectures[]` | **`sections` 추가**: 문자열 목록(섹션 = 슬라이드 제목). 각 80자 이내, 제어문자 제거, 최대 60개. 기존 `section_count`는 그대로 | 강의 제목 표시. 사용자가 올린 PPT의 제목을 그 사용자 화면에 보이는 것이고 **본문·글머리·대본·씬 제목은 계속 제외**한다 |
| `GET /api/jobs` | 예시를 항상 포함 (11/25부터 목록 상한 없음) | 상한이 있던 때 업로드가 많아도 예시가 밀려나지 않게 |

`result` 응답에 들어가는 키 전체: `slide_count, scene_count, skipped_slides, warning_count, templates, themes, lecture_count, total_duration_sec, mode, elapsed_sec, lectures[{n, duration_sec, scene_count, section_count, sections, templates, warning_count, video_url}]`. 섹션 이름이 들어가므로 개인 정보가 든 제목을 올리면 `GET /api/jobs/{id}`(인증 없음)로 누구나 볼 수 있다. 데모 서버라서 허용했고, 외부 공개 시에는 위 "외부 공개 시 최소 조치"의 접근 제한이 먼저다. 테스트(`test_register_result.py`)가 섹션 말고 씬 제목·본문·절대경로가 응답에 없는지 확인한다.

#### 웹의 흐름 B: 문서 → 목차 확인 → 영상과 PPT (`server/api/doc_flow.py`, 2026-10-26)

흐름 B(주제 + 문서 → 목차 → 승인 → 영상과 PPT)를 웹에서 쓸 수 있게 했다. 파이프라인 모듈(`sources`, `outline`, `outline_md`, `outline_to_video`)은 고치지 않고 그대로 부른다. deck 흐름과 같이 **항상 mock**이고 인자가 코드에 고정돼 있다.

| Method | Path | 설명 |
|--------|------|------|
| POST | `/api/doc-jobs` | multipart(파일이 없으면 urlencoded도 됨). `topic`(선택, 100자 이내. 비우면 문서에서 정한다), `audience`(선택, 60자), `minutes`(선택, 2~10, 기본 4), `files`(**1~10개, 없으면 400 `missing_doc`**, `.txt .md .markdown .pdf`, 합계 `MAX_UPLOAD_MB`). PDF는 `%PDF-` 시그니처. **PPTX는 400 `pptx_in_doc`**: 웹에서는 PPT를 "PPT로 만들기"(deck 흐름)로만 받는다. 같은 PPT를 두 군데 넣을 수 있으면 헷갈려서다 (파이프라인 `pipeline.sources`는 그대로 PPTX를 받으므로 CLI에서는 PPT를 참고 자료로 쓸 수 있다). 다른 필드·쿼리는 400 `unsupported_param`. `202 {job_id, state: "pending"}` |
| GET | `/api/jobs/{id}/outline` | 확인 화면용 목차: `title, audience, minutes, grounding, objectives, sections[{title, points[{text, sources}]}], warning_count, approved, scanned_files`. `scanned_files`는 스캔본으로 보여(`pdf_no_text`) 건너뛴 PDF의 올린 이름 목록이고, 화면은 이게 있을 때만 "텍스트 인식(OCR) 후 처음부터 다시" 안내를 띄운다. `sources`는 "올린 파일 이름 + 쪽/줄" 표시 문자열만 (원문 조각은 보내지 않는다) |
| POST | `/api/jobs/{id}/approve` | 본문 없음. 상태가 `review`인 흐름 B 작업만 (아니면 409 `not_in_review`). 목차를 `apply_md --approve --by "웹 화면"`과 같게 승인한 뒤 영상과 PPT를 만든다. 슬롯이 없으면 429 `busy`이고 `review` 상태로 남아 다시 승인할 수 있다 |
| GET | `/api/jobs/{id}/thumb` | 둘러보기 카드 썸네일(jpg, 폭 640). 영상이 완성될 때(대본 수정 뒤에도) 서버가 첫 강의 영상의 2초 지점을 렌더러의 ffmpeg로 뽑아 작업 폴더에 `thumb.jpg`로 둔다(제한 시간 30초, 실패해도 작업은 성공, 영상이 2초보다 짧으면 첫 프레임). 없으면 404 `thumb_not_found`. 로그인이 켜진 서버에서는 영상 주소처럼 보기 권한(`can_view`)이 필요하고, `GET /api/jobs` 줄의 `thumb_url`에 서명(만료 1시간)이 붙어 `<img>`가 헤더 없이 쓴다 (`auth.py`의 `MEDIA_RE`·`_SIGNABLE_RE`에 `thumb`만 추가). 목록 줄은 썸네일이 있을 때만 `thumb_url` 키가 생긴다. 이미 만든 작업은 `server/scripts/make_thumbnails.py`(기본 dry-run, `--apply`)로 한꺼번에 만든다 |
| GET | `/api/jobs/{id}/lectures/{n}/preview.jpg` | 재생바 미리보기 스프라이트(jpg). 영상이 완성될 때(대본 수정·도우미 적용 뒤에도) 썸네일 다음에 서버가 강의마다 2초 간격(300장을 넘으면 넓힘)으로 256×144 화면을 렌더러의 ffmpeg로 뽑아(한 번에 12장씩 입력을 열어 `-ss`, fps·tile 필터가 없어서) Pillow로 10칸씩 이어 붙여 강의 폴더에 `preview_N.jpg`와 `preview_N.json`(간격·장수·칸 수·영상 버전)으로 둔다 (`api/player_preview.py`). 새로 만들기 전에 옛 파일을 지우고, json의 영상 버전이 지금 영상과 같을 때만 내보낸다 (옛 그림이 새 영상에 붙지 않게). 실패해도 작업은 성공, 없으면 404 `preview_not_found`. 결과(`GET /api/jobs/{id}`의 `result.lectures[]`)와 대본 수정(`GET …/scenes`의 `lectures[]`) 응답의 강의마다 `chapters`(`lectures.json`의 `scene_boundaries`에서 `[{title, start}]`)와, 그림이 준비됐으면 `preview_url`·`preview_version`·`preview`({interval, count, cols, width, height})가 붙는다. 만드는 중이면 결과 응답에 `preview_pending: true`(화면이 5초마다 다시 묻는다). 권한·서명은 영상과 같다 (`MEDIA_RE`·`_SIGNABLE_RE`에 `preview.jpg` 추가). 작업을 지우면 다음 묶음 전에 멈춘다 |
| POST | `/api/jobs/{id}/retry` | 본문·쿼리 없음 (1KB 넘는 본문은 413). `failed`인 작업만 (서버 재시작으로 멈춘 `interrupted`, 취소한 `cancelled` 포함. 아니면 409 `not_retryable`). 같은 작업 폴더에서 이어서 돌린다: 흐름 A는 `inputs_key`로 끝난 단계를 다시 쓰고, 흐름 B는 자료·목차 단계가 끝나지 못했으면 그 단계부터(목차 폴더는 지운다), 목차가 있으면 확인 대기(review)로 돌려 고친 목차를 유지한 채 승인과 같은 길로 영상 단계를 다시 시작한다. 자동 진짜 실행 서버는 시작할 때와 같은 `auto_gate`·예상·예약을 다시 거친다 (음성 전에 멈췄으면 환불돼 있으므로 다시 예약, 시작 횟수는 1회 더 센다). 대본 단계(`script_gen_failed`)가 원인이면 실패했던 장면의 LLM 캐시 읽기만 건너뛴다(`core/retry_hint.py`, 요청 내용·캐시 키는 그대로). 슬롯이 없으면 429 `busy`이고 작업 상태는 그대로다. 시작하지 못하면 status.json·job.json을 원래대로 되돌린다. `202 {job_id, state: running}`. 다시 시도한 작업은 `GET /api/jobs/{id}`에 `retry_count`와 직전 오류 코드 `retry_from`이 붙는다 (안 한 작업은 예전과 같다). 관리자가 진짜로 승인했던 작업은 자동 모드가 아니면 409 |
| POST | `/api/jobs/{id}/name` | JSON `{name}` (4KB 넘으면 413, 쿼리 거절). `display_name`과 같은 정리(제어문자·경로 제거, 80자) 뒤 `job.json`의 `display_name`만 `approve_lock` 안에서 바꾼다. `200 {job_id, name}`. 빈 이름·형식 오류는 400 `bad_name`, 예시 작업은 409 `not_renamable`. 로그인이 켜진 서버에서는 소유자·관리자만 (남의 작업 404) |
| POST | `/api/jobs/{id}/cancel` | 본문·쿼리 없음 (1KB 넘는 본문은 413). 만드는 중(`running`)인 내 작업만: 취소 표시를 세우고 돌고 있는 Remotion·ffmpeg 자손을 죽이고(`core/proc.py`, 제한 시간 종료와 같은 방식) 단계 사이에서도 표시를 확인해 `failed(cancelled)`로 남기고 슬롯을 놓는다. `202 {job_id, state, cancelling}`. 환불은 기존 규칙 그대로(목소리 단계 전이면 환불). 돌고 있지 않거나 대본·읽는 법 수정 중이면 409 `not_cancellable`. 로그인이 켜진 서버에서는 소유자·관리자만 (남의 작업은 404, 로그인 없으면 401). 서버 대기열은 없다 |
| DELETE | `/api/jobs/{id}` | 본문·쿼리 없음 (1KB 넘는 본문은 413). 마이페이지 휴지통: 대기 중(`pending`)·만드는 중(`running`)·목차 확인 대기(`review`)·실패(`failed`)·다 만든 영상(`done`, 2026-11-25부터)인 작업의 작업 폴더를 지운다 (영상 파일까지, 되돌릴 수 없음). 만드는 중이면 먼저 취소하고 러너가 끝나길 최대 10초(`DELETE_STOP_WAIT_SEC`) 기다린다. 못 멈추면 지우지 않는다(취소는 걸려 있어 다시 누르면 지워진다). 지울 때는 `approve_lock` 안에서 다시 확인하고 폴더를 `.deleting-{id}`로 이름을 바꾼 뒤 `safe_rmtree`. `200 {job_id, deleted: true}`. 예시·대본 수정 중·취소할 수 없는 실행·못 멈춘 작업은 409 `not_deletable`. 소유자·관리자만 (남의 작업은 404, 관리자는 남의 전체 공개 영상도 지운다). 공유 캐시(TTS·LLM, 작업 폴더 밖)와 하루 한도 카운터는 그대로. 로그는 job_id와 이메일만 (2026-11-17) |
| POST | `/api/jobs/{id}/real-estimate` | **관리자만** (`X-Admin-Token`). 본문·쿼리 없음. 승인 전 목차(흐름 B) 또는 끝난 mock PPT 작업(흐름 A, 아래 "웹의 흐름 A 진짜 실행")의 진짜 실행 예상 (외부 호출 0회, 작업 폴더에 쓰지 않음). `200 {job_id, estimate_hash, estimate{scenes, claude{model,min_calls,max_calls}, tts{chars,chars_reserved}, limits{max_scenes,max_chars}, daily{limit,used,remaining_after}}, copyright_notice, busy}`. 상한 초과는 400 `estimate_exceeded`(`exceeded`, `estimate` 포함) |
| POST | `/api/jobs/{id}/real-approve` | **관리자만**. JSON `{"estimate_hash"}` 하나(다른 필드는 400 `unsupported_param`). 해시가 지금 계산과 같을 때만 하루 글자를 예약하고 `202 {job_id, state:"running", mode:"real"}`. 진짜 Claude·ElevenLabs로 장면 구성·대본·음성을 만든다 (목차 만들기는 mock). 흐름 A는 새 작업을 만든다 (아래). 기존 `approve`는 항상 mock |
| GET | `/api/jobs/{id}/deck.pptx` | 만든 PPT (영상 단계가 실패해도 대본 단계 뒤에 만들어졌으면 받을 수 있다) |

- **작업 폴더**: `job.json`(`flow: "doc"`, 주제·대상·분량, 올린 파일의 표시 이름), `status.json`, `inputs/01.pdf …`(저장 이름은 순번 + 확장자), `src/sources.json`, `outline/`, `video/`(= `outline_to_video`의 `--out`, 자기 `status.json`이 따로 있다).
- **단계**: `sources, outline, review, scenes, script, lecture`. 전체 `state`에 **`review`**가 더 있다: 자료·목차가 끝나고 `review` 단계가 `pending`이면 사람의 확인을 기다린다. 스레드는 여기서 끝나고 슬롯을 돌려준다. 서버를 다시 켜도 `interrupted`로 바꾸지 않는다.
- **주제를 비우면** `doc_flow.derive_topic`이 정한다: 첫 문서의 맨 위 제목(heading 경로의 첫 부분) → 첫 조각의 첫 줄 → 첫 파일 이름, 40자까지. 파이프라인 `run_outline`은 주제가 꼭 있어야 해서 웹이 채워 넘긴다(파이프라인은 그대로). 웹은 mock 이라 AI 를 부르지 않고, real 이면 Claude가 이 주제와 문서를 함께 읽고 강의 제목을 정한다. 정한 주제는 `job.json`에 `topic_auto: true`로 남기고, 목차가 나오면 목차 제목을 작업 이름으로 쓴다(그 전에는 첫 파일 이름).
- **웹은 문서가 필수다**: 주제만으로 만드는 경로(`grounding: "ai_knowledge"`)는 웹에서 막았다. CLI(`pipeline.outline --topic`만)는 그대로 된다.
- **문서가 있는데 읽을 글이 하나도 없으면** `sources` 단계가 실패한다 (주제만으로 조용히 넘어가지 않게). 건너뛴 이유에 스캔본 PDF가 있으면 `pdf_scanned`(화면이 OCR 안내), 아니면 `sources_empty`. 실패 화면은 사용자 문구가 있는 코드면 식별자 옆에 문구도 보여 준다.
- **목차 편집은 아직 없다**: 화면은 보고 승인만 한다. 고치려면 처음부터 다시 만든다. 다음 단계에서 `outline.md` 편집 → `apply_md`로 붙일 수 있다.
- **응답 키 변경**: `GET /api/jobs/{id}`와 `GET /api/jobs` 항목에 `flow`(`"deck"` | `"doc"`) 추가. `GET /api/config`에 `doc{extensions, max_files, max_upload_mb, topic_max_len, audience_max_len, min_minutes, max_minutes, default_minutes}` 추가. 흐름 B의 `result`: `scene_count, point_count, warning_count, templates, lecture_count, total_duration_sec, mode, elapsed_sec, pptx{slides, url}, lectures[...]`(deck과 같은 모양).
- **노출**: 목차 문장(자료에서 뽑은 문장)과 올린 파일 이름이 인증 없는 `GET /api/jobs/{id}/outline`으로 보인다. 섹션 이름과 같은 판단(데모 서버라 허용, 외부 공개 시 접근 제한이 먼저).
- 테스트: `server/tests/test_api_doc.py` (가짜 렌더러, 실제 API 호출 없음). 실제 렌더로 끝까지 확인(2분, 강의 1개 2분 10초, PPT 5장, 약 110초).
- 화면: 히어로 아래 `문서로 만들기 | PPT로 만들기` 전환(`App.jsx`, 첫 화면은 문서로 만들기), `components/DocPanel.jsx`(입력: 문서(필수)·주제(선택)·분량. 문서 칸에 PPT가 들어오면 넣지 않고 안내와 "PPT로 만들기로 옮기기" 버튼, .docx·.hwp 같은 다른 형식은 "PDF로 저장해서 올리기" 안내. 대상 입력란은 화면에서 뺐다, API의 `audience`는 선택으로 남아 있다), `components/OutlinePanel.jsx`(목차 확인), 결과 화면의 "PPT 받기".

#### 웹의 흐름 A 진짜 실행 (PPT로 만들기, `server/api/deck_real.py`, 2026-10-31)

PPT 업로드는 그대로 바로 mock으로 만든다. 진짜 실행은 **끝난 mock 작업의 `input.pptx`로 새 real 작업을 만드는 방식**이다 (사람이 무료 mock 결과로 변환 품질을 본 뒤 정한다). 같은 두 경로 `real-estimate`, `real-approve`를 작업의 flow로 나눠 쓰고, 토큰, 해시, 하루 카운터, 상한은 `real_run.py` 그대로다.

- **원본 자격**: 올려서 만든(`kind: upload`) 흐름 A 작업이 `done`이고, real로 만든 것이 아니고, `input.pptx`가 있어야 한다. 아니면 409 `real_source_invalid`와 이유 필드 `reason`(`example`, `real_made`, `not_done`, `already_real`, `input_missing`). 키는 이 검사 뒤에 읽는다 (호출 0회).
- **같은 원본에서 real은 한 번**: 승인하면 원본 `job.json`에 `real_job: <새 작업 id>`를 적는다(승인 잠금 안). 있으면 `already_real`이다. 하루 누적에 기대지 않는다. **음성 단계 전에 실패해 환불되면 `real_job`을 지워** 다시 시작할 수 있고, 음성 단계에 들어간 뒤 실패하거나 서버가 끊기면 지우지 않는다(예약도 유지).
- **예상**: 파이프라인 `dry_run`(외부 호출 0회). import·scenes 단계가 실제로 돌아 **슬라이드 그림용 LibreOffice가 뜨므로**(그림이 씬 수를 바꿔 생략할 수 없다) 임시 폴더에만 쓰고 원본 `input.pptx`는 읽기만 한다. 제한 시간 `REAL_ESTIMATE_TIMEOUT_SEC`(기본 90초)을 넘으면 504 `estimate_timeout`. 파이썬 스레드는 죽일 수 없어 계산 일꾼이 끝나는 순간(LibreOffice 자체 제한 안) 임시 폴더를 지우고, 그때까지 새 예상은 429 `busy`다. 응답 모양은 흐름 B와 같고 Claude 호출은 씬 수 n~2n(장면 구성 호출이 없다), 저작권 문구는 PPT용이다.
- **해시**: 흐름 B의 입력 대신 `input.pptx`의 sha256, `SLIDE_IMAGES` 설정값, 고정한 style·자막을 넣는다 (예상과 실행이 같은 원본·같은 설정이어야 한다).
- **승인**: 새 작업을 만들어(`input.pptx` 복사, `job.json`에 `mode: real`과 `real{reserved_chars, hash8, source}`) 시작하고 `202 {job_id(새 작업), state, mode: "real", source_job_id}`를 돌려준다. 하루 카운터 예약은 새 작업 id로 한다. 시작하지 못하면 예약, 새 작업 폴더, 원본 표시를 되돌린다.
- **고정한 값**: `style=explainer`, `subtitles=burn`, `allow_length_warning=True`(서버 고정, 길이 위반만 남은 씬은 경고로 통과하고 마커 위반은 중단), 씬 12·글자 2500·하루 6000자. 설명형(explainer) real은 요청 본문이 필요해 별도 PR이다. 흐름 A에는 도입·마무리 장면이 없다.
- 진짜 음성 영상(`deck_result.json`의 `models.tts`)의 대본 수정은 `WEB_REAL_AUTO`가 꺼진 서버에서는 `real_edit_not_supported`이고, 켜진 서버에서만 고칠 수 있다(아래 "진짜 음성 영상의 대본 수정"). 갤러리 `mode: real`(flow `deck`). 새 작업이 생기므로 갤러리에 원본 mock과 real이 둘 다 보인다.
- 테스트: 안전 조건은 `test_api_real.py`가 flow(doc, deck)로 같이 고정하고, 흐름 A 전용은 `test_api_real_deck.py`.

#### 웹의 자동 진짜 실행 (`WEB_REAL_AUTO`, `server/api/main.py`, 2026-11-02)

공개 데모에서 업로드만 하면 소리 있는 영상이 만들어지게 하는 서버 스위치다. **기본 꺼짐이고 꺼져 있으면 응답, 작업 폴더, 카운터 파일, 파이프라인 인자가 바이트까지 예전과 같다**(테스트 `test_api_real_auto.py`가 고정). 켜려면 `WEB_REAL_AUTO=1`과 `WEB_ALLOW_REAL=1`, `WEB_ADMIN_TOKEN`(관리자 헤더로 쓰이지 않고 해시 키로만 쓰인다)이 모두 있어야 한다. 요청 본문, 쿼리, 헤더로는 켤 수 없다(새 필드가 없고 `unsupported_param` 거절 그대로).

- **사용자 확인 단계만 자동 승인**이다. 씬 12·글자 2,500·하루 6,000자 예상, 하루 카운터 예약(예상의 110%), 실행 직전 `confirm_matching`, 음성 전 실패 환불은 관리자 경로와 같은 코드다. 해시는 같은 잠금 안에서 방금 계산한 값이라 사람이 본 값과 비교하지 않는다.
- **흐름 B**: 기존 `POST /api/jobs/{id}/approve`가 진짜 실행으로 이어진다 (`202 {job_id, state: "running", mode: "real"}`, 자막은 burn 고정). 관리자 경로와 같은 `start_real_doc`을 쓴다.
- **흐름 A**: `POST /api/jobs`가 mock 없이 바로 진짜 실행을 시작한다. 예상 계산(LibreOffice 포함, 제한 시간 `REAL_ESTIMATE_TIMEOUT_SEC`)은 **작업 스레드 안**에서 하고(`auto_deck_work`, `deck_real.estimate_for_deck/run_real` 재사용), 상한을 넘으면 `status.json`의 `import` 단계 오류가 `estimate_exceeded`이고 호출 0회, 예약 0이다. `GET /api/jobs/{id}`에 넘은 상한 코드 `exceeded`(`job.json`의 `real_exceeded`)가 더해진다(그 경우에만).
- **사전 확인**: 키·보이스가 없으면 503 `real_not_configured`(mock으로 대체하지 않는다), 오늘 글자 상한이나 작업 횟수 상한이 이미 찼으면 파일을 저장하기 전에 400 `estimate_exceeded`(`exceeded`: `daily_chars_exceeded`, `daily_jobs_exceeded`).
- **하루 작업 횟수**: `REAL_DAILY_JOBS`(기본 15). 진짜 실행 시작마다 1회로 세고 실패해도 돌려주지 않는다(시작조차 못 했을 때만 되돌린다). 하루 카운터 파일의 `starts` 키(자동 모드가 센 날에만 적힌다). 자동 모드 서버에서는 관리자 경로의 시작도 센다.
- **공개 응답**: `estimate_exceeded`에서 `estimate.daily`(하루 사용량과 상한)는 뺀다. `GET /api/config`에는 켜졌을 때만 `real_auto{max_chars, max_scenes}`가 생긴다.
- **화면**: 업로드·문서 화면에 "소리 있는 영상으로 만들어져요 (한 번에 최대 2,500자 사용)", `estimate_exceeded`는 하루 한도 소진과 자료가 너무 김으로 나눠 안내한다(`format.js`).
- **최악의 비용**: 하루 TTS 글자는 예약 합계 6,000자(예상 5,454자 + 대본 ±10%)로 묶이고, Claude 호출은 하루 15회 × 작업당 최대 25회(씬 12) 이하다.

#### 로그인 (`AUTH_REQUIRED`, `server/api/auth.py`, 1단계: 이메일 + 비밀번호, 2026-11-05)

공개 사이트에서 사용자를 구분한다. **기본 꺼짐이고 꺼져 있으면 응답, 작업 폴더(`job.json`에 `owner` 없음), 카운터 파일, CORS 허용 헤더가 바이트까지 예전과 같다**(테스트 `test_auth.py::test_off_changes_nothing`). 구글 로그인과 고정 도메인은 하지 않았다(2단계). 계정은 기본적으로 관리자가 Supabase 대시보드에서 만든다. 가입 화면은 `AUTH_OPEN_SIGNUP=1`일 때만 보인다(아래).

| 변수 | 기본 | 설명 |
|------|------|------|
| `AUTH_REQUIRED` | 꺼짐 | 켜면 `/api/health`, `/api/config`, 서명 주소 외 모든 `/api/*`가 로그인을 요구한다. 설정이 빠졌으면(`SUPABASE_URL`이 https가 아님, `ADMIN_EMAILS` 없음) **시작을 거절**한다 |
| `ENV` | `dev` | `prod` 또는 `production`(대소문자·앞뒤 공백 무시)이면 운영 서버로 보고, `AUTH_REQUIRED`가 꺼져 있으면 mock 모드여도 **시작을 거절**한다(`api/auth.py` `require_login_in_prod`). 빈 값은 `dev`와 같다. 그 밖의 값은 `dev`처럼 동작하고 `api.doctor`가 `[주의]`로 알린다. mock·실제 실행과는 무관하다 |
| `SUPABASE_URL` | 없음 | `https://<프로젝트>.supabase.co`. JWKS(`/auth/v1/.well-known/jwks.json`)와 발급자(`/auth/v1`) 확인에 쓴다 |
| `SUPABASE_ANON_KEY` | 없음 | 공개 키(브라우저 로그인용). `/api/config`의 `auth`로 화면에 전달한다. **service role 키는 서버·화면 어디에도 두지 않는다** |
| `ALLOWED_EMAILS`, `ADMIN_EMAILS` | 없음 | 쉼표 구분(대소문자 무시). 환경변수로만 읽고 코드·테스트·문서에 실제 이메일을 쓰지 않는다. 관리자는 허용 목록에 없어도 된다. 목록에 없는 계정은 403 `forbidden` |
| `AUTH_OPEN_SIGNUP` | `0` | `0`이면 위 동작이 바이트까지 그대로다(`ALLOWED_EMAILS`·`ADMIN_EMAILS` 목록만 통과, `/api/config`의 `auth`에 `signup` 키 없음). `1`이면 JWT가 유효하고 **이메일 인증이 끝난 사용자**(JWT `user_metadata.email_verified`가 `true`)는 허용 목록에 없어도 일반 사용자로 통과하고, `/api/config`의 `auth.signup`이 `true`가 되어 화면이 "가입하기"를 보인다. 관리자는 여전히 `ADMIN_EMAILS`만이다. 사용자별·전체 하루 상한은 그대로 적용된다. **전제: Supabase의 Confirm email이 켜져 있어야 안전하다.** `email_verified`는 세션을 가진 사용자가 `updateUser`로 직접 바꿀 수 있는 값이라, Confirm email이 꺼져 있으면 가입 즉시 세션이 생겨 누구나 이 값을 `true`로 만들어 통과할 수 있다(켜져 있으면 인증 메일을 누르기 전에는 세션 자체가 없다). Confirm email을 켜기 전에는 `1`로 두지 않는다 |
| `AUTH_URL_SECRET`, `AUTH_URL_TTL_SEC` | 없음(서버를 켤 때마다 새로 만듦), `3600` | 서명 주소의 HMAC 키와 만료. 키가 없으면 재시작 때 이미 받은 주소가 모두 무효가 된다(화면이 다시 받는다) |
| `USER_DAILY_CHARS`, `USER_DAILY_JOBS` | `2000`, `3` | 사용자 한 명의 하루 진짜 음성 예약 글자와 시작 횟수. **전체 `REAL_DAILY_CHARS`·`REAL_DAILY_JOBS` 위에 추가**로 센다. 관리자도 같다(올리려면 이 값을 올린다) |

- **토큰**: 브라우저가 Supabase에서 받은 access token(JWT)을 헤더 **`X-Auth-Token`**에 싣는다(Caddy 비밀번호가 `Authorization`을 쓰는 동안 충돌하지 않게). 서버는 **JWKS 공개키로만** 검증한다: `alg`는 ES256만(`none`, HS256 등은 거절), `kid` 필수, `exp`, `nbf`, `iss`, `aud=authenticated`, `sub`, `email` 확인. 공개키는 10분 캐시하고 모르는 `kid`가 와도 30초에 한 번만 다시 받는다. **Supabase 프로젝트의 서명 키가 HS256(공유 비밀)이면 모든 로그인이 `invalid_token`이다**: 대시보드에서 비대칭(ES256) 서명 키로 바꿔야 한다. 오류: 401 `login_required`(헤더 없음), 401 `invalid_token`, 403 `forbidden`.
- **접근 규칙**(`AuthMiddleware`, 본문을 읽기 전에 적용): 업로드와 목록은 허용된 사용자 누구나. 작업은 `job.json`의 `owner`(소문자 이메일, 예전 방식은 `public`)와 `visibility`(`private` 기본 | `public`)로 정한다. 공개 범위의 결정·API·화면·나중에 바뀔 수 있는 것은 `docs/visibility/README.md`(2026-11-14).

| | 관리자 | 소유자 | 전체 공개 작업 (`visibility: public` 또는 예전 `owner: public`) | 등록한 예시 | 소유자 없는 기존 작업 |
|--|--|--|--|--|--|
| 상태, 결과, 영상, 자막 | O | O | O (허용된 로그인 사용자) | O | 관리자만 |
| 그 밖의 GET (대본 `scenes`, 목차, 읽는 법, PPT 받기, 원본 자료 `inputs`) | O | O | O (허용된 로그인 사용자) | 소유자와 관리자만 | 관리자만 |
| GET 이 아닌 요청 (승인, 수정, 미리듣기, 공개 범위 바꾸기 `POST .../visibility`) | O | O | 소유자와 관리자만 | 소유자와 관리자만 | 관리자만 |
| `real-estimate`, `real-approve` | O (**관리자 로그인이 곧 관리자 확인**, `X-Admin-Token`은 보지 않는다. 키는 해시 키로만 계속 필요) | 403 | 403 | 403 | 403 |

  남의 작업은 있는지도 알려 주지 않으려고 403이 아니라 404 `job_not_found`다. 등록한 예시(`kind: example`)는 `public`과 같이 본다(소유자를 따로 지정하지 않아도 예시 목록이 비지 않게).
- **목록** `GET /api/jobs`: 보이는 작업만, 줄마다 `scope`(`mine` | `public` | `other`(관리자만))와 `visibility`, `owner`(만든 사람 이메일). `GET /api/jobs/{id}`에도 `visibility`, `owner`, `can_edit`가 더해진다. 화면의 둘러보기는 `other`를 빼고, 마이페이지(= 내 작업, 관리자는 전체)는 `mine`과 `other`를 보인다.
- **소유자**: 업로드(`POST /api/jobs`, `/api/doc-jobs`)가 로그인한 이메일을 `job.json`에 적는다. 흐름 A의 진짜 실행으로 새로 만든 작업은 원본의 소유자를 이어받는다. 지정과 변경은 서버에서 `python -m api.assign_owner <작업 id> <이메일 | public>`(`--clear`로 지움, `job.json`의 `owner`만 바꾼다).
- **서명 주소**: `<video>`, `<track>`, 내려받기는 헤더를 못 보내므로 `GET /api/jobs/{id}`와 `GET .../scenes` 응답 안의 영상·자막(vtt, srt)·PPT 주소에 `?exp=<만료>&sig=<HMAC-SHA256(경로|만료)>`가 붙는다(만료 1시간). 쿼리가 정확히 이 둘일 때, 그 경로에 대한 서명일 때만 헤더 없이 통과하고 다른 작업이나 다른 경로(목차, 대본 등)는 열리지 않는다. PPT 주소는 편집 권한이 있는 사람의 응답과 전체 공개 작업에만 서명이 붙는다(대본이 노트에 들어 있다). 화면은 결과를 열어 둔 채 45분마다 작업을 다시 받아 주소를 새로 받는다.
- **사용자별 하루 상한**: `Usage`가 같은 잠금 안에서 소유자별 글자와 시작 횟수를 센다(카운터 파일의 `owners`, `user_starts`는 로그인이 켜진 날에만 적힌다). 넘으면 400 `estimate_exceeded`의 `exceeded`가 `user_chars_exceeded` 또는 `user_jobs_exceeded`(전체 상한은 기존 `daily_*`). 씬 수정의 예약(`<작업>:edit:...`)은 글자만 세고 시작으로 세지 않는다. 환불 규칙은 기존과 같다(시작조차 못 했을 때만 시작 횟수를 돌려준다). 소유자 없는 작업은 전체 상한만 걸린다. 자동 진짜 실행 서버는 업로드 전에 사용자 상한도 먼저 본다.
- **화면**: `src/auth.js`(Supabase 클라이언트는 `config.auth`가 켜졌을 때만 동적으로 불러온다), `components/LoginPanel.jsx`(이메일+비밀번호. `auth.signup`이 켜졌을 때만 가입 전환: 비밀번호 확인, 8자 이상, 가입 뒤 "메일의 인증 링크를 눌러 주세요" 안내. 인증 링크로 돌아와도 로그인 상태는 아니라서 한 번 로그인해야 한다. 허용되지 않은 계정은 안내와 다른 계정으로 로그인), `components/MyPage.jsx`, `TopNav`의 계정·마이페이지·로그아웃. `api.js`가 요청마다 `X-Auth-Token`을 싣고 401이면 로그아웃한다. 영상 다운로드 저장은 그대로다.
- **알려진 한계**: 속도 제한은 여전히 IP 기준이다. 목록은 상한이 없다(2026-11-25, 예전 사용자별 최근 20개. 마이페이지는 화면에서 쪽을 나누고, 첫 화면 둘러보기는 화면에서 최신 20개만). 마이페이지에는 지우기가 없다. 로그아웃 후에도 이미 받은 서명 주소는 만료(1시간)까지 쓸 수 있다. 테스트: `server/tests/test_auth.py`, `test_auth_signup.py`(열린 가입)(진짜 Supabase 호출 없음, 가짜 JWKS와 example.com 이메일).

#### 웹의 대본 수정 (씬 하나, `server/api/scene_edit.py`, 2026-10-31)

결과 영상에서 씬 하나의 대본을 고치고 그 씬만 다시 만든다. `pipeline.edit_scene`을 부르며(폴더·결과 파일 이름은 `layout` 인자로 받는다. 기본값은 흐름 A라 CLI와 흐름 A 결과는 그대로), 항상 mock이다(요청에 llm/tts를 실을 방법이 없다). 계약과 화면 명세는 `docs/scene_edit/README.md`.

| Method | Path | 설명 |
|--------|------|------|
| GET | `/api/jobs/{id}/scenes` | 편집 화면 열기: `editable, reason, lectures[], scenes[](items, script, original_script, chars, target_chars, start_sec, cues), edits.history[], limits`. **대본 본문이 나가는 유일한 응답**이다(작업 목록, 상태, 오류, 검사 응답에는 없고 테스트가 고정한다) |
| POST | `/api/jobs/{id}/scenes/{n}/check` | JSON `{script}`. 저장하지 않고 `{ok, changed, chars, target_chars, errors[], warnings[]}`(숫자와 kind만). 진짜 음성 영상(자동 모드가 켜진 서버)이면 `tts{mode: "real", new_chars, exceeded[]}`가 더해진다(호출 0회) |
| POST | `/api/jobs/{id}/scenes/{n}/edit` | 같은 요청. 검사를 통과하면 `202 {job_id, state: "running"}`, 뒤에서 `edit_scene`이 그 씬만 다시 렌더. 진행은 `GET /api/jobs/{id}`의 `edit{state, scene, error}` |

- **범위**: 흐름 A(PPT로 만든 영상)와 흐름 B(문서로 만든 영상) 모두. 흐름 B는 결과 폴더가 `<작업>/video`이고 `edit_scene.LAYOUT_DOC`(`1_scenes/2_script/3_lecture`, `video_result.json`)로 부른다. 등록한 예시는 항상, 진짜 음성 결과는 `WEB_REAL_AUTO`가 꺼진 서버에서 `real_edit_not_supported`(`edit_scene.load_result_dir`의 거절과 같다. 켜진 서버는 아래 "진짜 음성 영상의 대본 수정"), 만드는 중(흐름 B는 목차 확인 대기와 승인 뒤 만드는 중 포함)은 `not_done`. 고칠 수 없는 작업에 POST하면 같은 코드로 409. `flow_not_supported` 코드는 `uploads.py`에 남아 있지만 지금은 돌려주지 않는다.
- **진짜 음성 영상의 대본 수정** (`edit_scene.apply_scene_edit(allow_real=True)`, `api/scene_edit.py`, `api/real_run.py`의 `BudgetedTTS`, 2026-11-02): 진짜 음성으로 만든 영상(흐름 A와 B)도 웹에서 고쳐 고친 씬만 음성을 다시 만들고 영상을 갱신한다. 지금은 `real_edit_not_supported`(409)로 거절하던 것을 아래 조건에서만 연다.
  - **열리는 조건**: `settings.real_auto_enabled()`(`WEB_REAL_AUTO`, `WEB_ALLOW_REAL`, `WEB_ADMIN_TOKEN`)일 때만. 요청 본문·쿼리·헤더로는 켤 수 없다(`unsupported_param`, `bad_request` 그대로). 꺼진 서버와 등록한 예시는 `real_edit_not_supported` 그대로다(테스트 `test_edit_scene.py`, `test_api_scene_edit*.py`, `test_api_real.py`의 기존 단언이 고정). mock 작업의 응답과 파이프라인 인자는 바이트까지 예전과 같다(`GET …/scenes`의 `real`, `limits.real_edit_*`와 check의 `tts`는 진짜 음성 결과에만 붙는다).
  - **고친 씬만 음성 호출**: 보이스는 결과의 `models.voice_id`를 그대로 쓰고(서버 환경값이나 요청값은 쓰지 않는다), 나머지 씬은 ElevenLabs 디스크 캐시를 쓴다. 발음 사전이 적용된 음성 글자로 센다. 자막은 원래 모드(file, burn)로 다시 만든다. `deck_result.json`의 `calls.tts`(원래 실행 통계)는 갱신하지 않고 숫자는 `edits/history.json`에만 남는다(`tts_mode: "real"`, `speech_chars_new`).
  - **예약 글자 = 새로 부를 글자**: 서버가 `lecture.speech_plan`(호출 없음, 키 불필요)으로 고친 대본을 넣은 전체 씬의 캐시 적중을 보고 `new_chars`(캐시에 없는 씬의 음성 글자 합계)를 계산한다. 글자가 정확하므로 1.0배로 예약한다(`RESERVE_FACTOR` 1.1을 쓰지 않는다). `ELEVENLABS_CONTEXT_CHARS`가 켜져 있으면 앞뒤 씬 글이 요청에 들어가 이웃 씬도 캐시를 놓칠 수 있고, 그것도 계산에 들어간다. 음성 캐시가 사라졌으면 전 씬이 새 글자라 상한에서 거절된다. 하루 카운터 키는 `<작업 id>:edit:<무작위 8자>`로 원래 작업의 예약을 덮어쓰지 않고, 하루 시작 횟수(`REAL_DAILY_JOBS`)에는 세지 않는다.
  - **상한(호출 0회로 거절, 파일을 쓰기 전에)**: ① 한 번에 새로 부를 글자 `REAL_EDIT_MAX_CHARS`(기본 600, 씬 하나는 `TTS_MAX_CHARS`도 넘으면 안 된다) 초과는 400 `edit_chars_exceeded`, ② 한 작업의 진짜 음성 수정 횟수 `REAL_EDIT_MAX_COUNT`(기본 5, `history.json`의 `tts_mode: real` 기록으로 센다. 서버가 끊겨 기록 없이 사라진 시도는 못 세지만 하루 글자 상한이 막는다) 초과는 400 `edit_count_exceeded`, ③ 하루 `REAL_DAILY_CHARS`는 `usage.reserve`가 잠금 안에서 확인하고 넘으면 400 `estimate_exceeded`(`exceeded: ["daily_chars_exceeded"]`). 키·보이스가 없으면 503 `real_not_configured`. 검사 응답은 하루 사용량 숫자를 싣지 않고 넘은 코드(`tts.exceeded`)만 싣는다.
  - **예산 막이**: 수정에 쓰는 provider는 `BudgetedTTS`로 감싼다. 캐시에 없는 요청을 보내기 직전에 예약한 글자와 씬 상한을 확인해 넘으면 보내지 않고(`tts_failed`), 보내기 직전에 `started`를 세운다. 예약을 계산한 뒤 캐시가 사라지는 경우를 막는다.
  - **정산(기존 규칙과 같다)**: 요청을 보내기 전에 실패하거나 시작하지 못하면(슬롯 `busy`, 검사 실패 등) 환불한다. 음성 요청을 보낸 뒤 실패하거나 서버가 끊기면(`interrupted`) 환불하지 않는다. 실패해도 영상은 고치기 전 그대로 나간다. 흐름 B는 성공 뒤 `deck.pptx` 노트를 호출 없이 다시 낸다.
  - 테스트: `test_edit_scene_real.py`(파이프라인과 mock 경로 골든), `test_api_scene_edit_real.py`(흐름 A와 B). 가짜 http를 꽂은 `ElevenLabsTTS`와 가짜 렌더러만 쓰고 진짜 호출은 없다.
- **읽는 법(발음) 수정 웹 API (2026-11-05, `api/pronunciation.py`)**: 대본은 그대로 두고 이 영상 용어집(`glossary.json`)의 읽는 법만 바꿔 음성 글자가 바뀐 씬만 다시 만든다(`edit_scene.apply_glossary_edit`). 권한·잠금·진짜 음성 규칙은 대본 수정과 같다(로그인이 켜져 있으면 소유자·관리자만, `approve_lock`, `WEB_REAL_AUTO` 서버만 진짜 음성 결과, 상한·예약·정산은 `scene_edit.plan_preview`/`reserve_preview` 공통).
  - `GET /api/jobs/{id}/pronunciation`: `{job_id, editable, reason, glossary: {낱말: 읽는 법}, scenes: [{n, text(대본 글자), speech_text(목소리가 읽는 글자), replacements: [{word, say, text: [a,b], speech: [c,d]}]}], unsure: [{word, kind, hint, count, scenes}]}`. 대본·음성 글자가 나가는 유일한 곳(대본 수정의 GET scenes와 같은 권한). `unsure`는 사전·용어집으로 바꾼 뒤에도 남은 영어 낱말(`media.pron_check`, 추천 읽기는 참고용).
  - `POST …/pronunciation/check` `{"entries": {"낱말": "읽는 법" | null}}`: 저장 없이 `{ok, scenes(바뀌는 씬), errors}`, 진짜 음성이면 `tts: {mode, new_chars, exceeded}`. null은 지우기. 영어로 시작하면 `words`, 아니면 `phrases`.
  - `POST …/pronunciation` 같은 본문: 바뀌는 씬이 있으면 202 `{state: running, changed: true, scenes}`, 진행은 `GET /api/jobs/{id}`의 `edit`(`scene`은 null). 없으면(지금 대본에 없는 낱말) 저장만 하고 200 `{state: done, changed: false, scenes: []}`. 실패하면 용어집과 영상은 고치기 전 그대로.
  - 본문 규칙: `entries` 외 키·쿼리는 400, 낱말 50개·16KB 초과는 413 `glossary_too_large`, 형식 오류(빈 읽는 법, `{{ }}`, 영어 낱말 규칙)는 422 `glossary_invalid`. GET scenes의 `edits.history`에는 읽는 법 수정이 `kind: "glossary"`, `scenes`로 나온다(대본 수정 항목은 예전과 같다).
  - mock 음성은 글자 수로 길이가 정해져, 읽는 법의 글자 수가 같으면 소리·영상이 같아 렌더 캐시가 적중한다(진짜 음성은 소리가 달라 다시 렌더). 서버가 수정 도중 끊기면 용어집은 새 값으로 남을 수 있다(대본 수정의 `.edit_pending` 같은 되돌리기는 아직 없음).
  - 테스트: `test_api_pronunciation.py`(mock, 권한), `test_api_pronunciation_real.py`(진짜 음성: 그 낱말이 든 씬만 ElevenLabs로, 그 글자만 예약, 상한 초과는 호출·저장 0).
- **계정(회사) 용어집 (2026-11-05, `api/glossary_store.py`)**: 한 번 등록한 읽는 법을 다음에 올리는 영상부터 처음부터 쓴다. 저장은 `<GLOSSARY_STORAGE_DIR>/<계정 키>.json`(기본 `storage/glossary`, 작업 폴더 밖이라 정리에 지워지지 않는다. 계정 키는 이메일 sha256 앞 24자라 파일 이름에 이메일이 없다. 로그인이 꺼진 서버는 공용 `shared` 하나). 상한 `GLOSSARY_MAX_ENTRIES`(기본 500). 업로드(흐름 A, B)할 때 계정 용어집을 작업 폴더 `glossary.json`으로 복사하고(비어 있으면 쓰지 않아 작업 폴더가 예전과 같다), 흐름 A는 결과 폴더의 그 파일을, 흐름 B는 승인 뒤 `outline_to_video --glossary`로 `video/glossary.json`을 쓴다. 이미 만든 영상은 나중에 계정 용어집을 바꿔도 그대로다.
  - `GET /api/glossary` → `{glossary: {낱말: 읽는 법}, max_entries}`, `POST /api/glossary` `{"entries": {...}}`(null은 지우기, 128KB까지). 화면은 대본 수정의 발음 교정 한 곳에서 낱말·읽는 법을 적고 [적용하기]로 보낸다(기본 접힘). 여러 개를 한꺼번에 넣는 화면은 없다(API는 한 번에 여러 개를 받는다).
  - `POST /api/jobs/{id}/pronunciation`의 선택 키 `account: true`면 이 영상 저장이 받아들여진 뒤 요청한 사람의 계정 용어집에도 저장한다(화면의 "모든 영상에 적용" 체크, 기본 꺼짐. 등록 목록의 ✕로 지울 때 "모든 영상" 표시가 있으면 확인 뒤 계정 용어집에서도 지운다).
- **읽는 법 확인 보강 (2026-11-05)**: ① 용어집의 영어 낱말은 대소문자 변형(전부 대문자·소문자·첫 글자만 대문자)에도 적용된다(직접 등록한 표기와 공통 사전 표기는 덮지 않고, 공통 사전은 지금처럼 대소문자 구분). ② 추천 읽기는 여러 개(`hints`): 용어 추천 목록 `media/term_suggestions_ko.json`(IT·스타트업 용어 약 70개, 대소문자 무시) 다음 한 글자씩 읽기. 자동 적용은 없다. ③ 숫자·기호 표기(버전 `v2.0`, 배수 `3.5x`, 비율·슬래시·범위 `1:1` `24/7` `10~20`)도 확인 필요로 찾고 한자어 읽기를 추천하며 `phrases`에 등록할 수 있다. 더 긴 표기의 일부(`1:10`, `11:1`, `1:1:2`, `v2.0.1`, `13.5x`)는 바꾸지 않는다. 그냥 숫자·`10%`·`7.7`은 대상이 아니다.
- **동시성**: 수정은 기존 렌더 슬롯 하나를 쓴다(가득 차면 429 `busy`). 같은 작업을 이미 고치는 중이면 409 `edit_busy`. 수정과 목차 저장(PUT)은 같은 `approve_lock`으로 겹치지 않는다(PUT은 흐름 B 전용이라 흐름 A 작업에는 409 `not_in_review`). 흐름 B는 고치는 동안 작업 `state`를 `running`으로 두므로(`start_edit_record`) 수정 중의 목차 저장·승인도 409 `not_in_review`이고, 승인 뒤 영상을 만드는 중에는 수정이 `not_done`이다. 수정과 승인은 같은 `approve_lock` 안에서 상태를 확인한다.
- **흐름 B의 파일 분리**: `edit_scene`은 `video/status.json`, `video/video_result.json`, `video/edits/`만 쓰고, 작업 폴더의 `status.json`(`edit` 필드)은 API만 쓴다. 서로 키를 덮어쓰지 않는다(테스트가 고정). 끝나면 API가 작업 `status.json`을 `done`으로 되돌리고, 실패하면 `video/status.json`도 `done`으로 되돌려 같은 영상을 다시 고칠 수 있다.
- **실패와 재시작**: `edit_scene`은 실패하면 작업 전체 `state`를 `failed`로 적는다. 그러면 영상 API와 PPT 받기(`done`일 때만 나간다)가 막히므로, API가 시작 전 `status.json`을 보관했다가 실패하면 `state`를 `done`으로 되돌리고 `edit`에는 실패 코드(`render_failed` 등)만 남긴다. 시작 전 `scenes.json`(흐름 A `3_script/`, 흐름 B `video/2_script/`) 복사본(`.edit_pending.json`)도 두어, 서버가 다시 켜지며(`sweep_interrupted`) `edit.state: running`이던 작업은 대본을 되돌리고 `edits/.lock`을 지우고 `done`, `edit.error: "interrupted"`로 바꾼다.
- **고치면 대본만 바뀐다**: `scenes.json`의 `script`만 바뀐다. 화면에 보이는 글(제목, 키워드)은 그대로다. 흐름 B는 수정이 성공한 직후 API(`scene_edit.refresh_pptx`)가 `deck.pptx`를 같은 장면 정보에서 다시 내보낸다(`scenes_to_pptx.build_pptx`, 외부 호출 없음). 바뀌는 것은 슬라이드 노트뿐이다. 임시 파일에 만든 뒤 `os.replace`로 바꾸고, 실패해도 수정은 성공이며 옛 파일이 그대로 남고 `video_result.json`의 `pptx`에 `stale: true, error: "pptx_failed"`(코드만, 대본 문장 없음)를 적는다. 다음 수정이 성공하면 표시가 지워진다. 이 사실을 알리는 필드는 응답에 넣지 않았고 화면 문구는 ①과 나중에 맞춘다.
- **한계(흐름 B)**: ① 수정이 끝난 흐름 B 작업은 목차를 다시 고칠 수 없다(`PUT .../outline`과 `POST .../approve`가 409 `not_in_review`). 목차를 바꾸려면 새 작업을 만든다. ② `deck.pptx`는 수정할 때마다 다시 만들어지므로 사용자가 내려받은 PPT를 PowerPoint에서 직접 고친 내용은 덮어쓴다(서버 파일은 옛 버전을 보관하지 않는다). 이미 내려받은 파일은 그대로다.
- **남은 과제**: ① `SceneEditor.jsx`가 `editable: false`일 때 `scene`이 없어도 `reason` 문구를 보이게, 흐름 B 문구 정리(① 윤서). ② AI로 다시 쓰기는 조장. 진짜 음성 수정은 위 조건(자동 모드가 켜진 서버)으로 열렸다.
- 테스트: `server/tests/test_api_scene_edit.py`(흐름 A), `test_api_scene_edit_doc.py`(흐름 B), `test_edit_scene_layout.py`(layout 기본값이 흐름 A 결과를 바꾸지 않음), `test_edit_scene_real.py`와 `test_api_scene_edit_real.py`(진짜 음성 영상 수정) (가짜 렌더러, `pipeline.scene.subprocess`를 막아 진짜 Remotion이 뜨면 실패).

#### 예시 결과 등록 (서버에서만, `server/api/register_result.py`)

```bash
# 저장소 루트에서. 결과 폴더는 deck_to_video 의 --out 폴더 (진짜 음성 결과만 받는다)
server/.venv/bin/python -m api.register_result "$PWD/tmp/real_good" --name "OSI 7계층 (진짜 음성)"
server/.venv/bin/python -m api.register_result --remove <job_id>      # 등록한 예시 삭제 (직접 올린 작업은 지우지 않는다)
```

- 웹에서 부르는 라우트는 없다. `JOBS_DIR`에 쓰는 사람은 서버에 들어올 수 있는 사람뿐이다.
- 검증: `status.json`의 `state`가 `done`, `deck_result.json`이 있고 `calls.tts.mode`가 `real`(라벨이 "진짜 음성"이라 mock을 섞지 않는다), `4_lecture/lectures.json`의 강의 수가 `deck_result.json`과 같고, 강의마다 파일 이름 형식(`[A-Za-z0-9_.-]+\.mp4`)·일반 파일(심볼릭 링크 아님)·`4_lecture` 밖으로 안 나감·mp4 시그니처(`ftyp`)·크기 > 0. 결과 폴더 자체가 심볼릭 링크여도 거절한다. 같은 표시 이름의 예시가 이미 있으면 거절한다. 실패 메시지에는 절대경로를 싣지 않는다.
- **복사 대 참조**:

| | 복사 (채택) | 참조 (job.json 에 원본 경로 기록) |
|--|-------------|-----------------------------------|
| 장점 | 영상 제공은 지금과 같은 코드·같은 검증(JOBS_DIR 직접 하위, 심볼릭 링크 거부). 원본 폴더를 지우거나 옮겨도(`tmp/`는 gitignore) 예시가 남는다 | 디스크를 더 쓰지 않는다 |
| 단점 | 영상 용량만큼 중복(강의 하나가 약 10MB, N강이면 약 10MB × N) | 영상을 JOBS_DIR 밖에서 서비스하게 되어 경로 이탈 검증을 새로 넣어야 하고(= 안전 규칙이 약해질 여지), 원본이 사라지면 조용히 깨지며, job.json에 절대경로가 남는다 |

  추천은 복사다. 이유는 안전 규칙을 그대로 두는 것이 용량 몇십 MB보다 중요하고, 필요한 파일만 가져와서 늘어나는 양이 영상뿐이기 때문이다. 복사 대상은 `status.json`, `deck_result.json`, 절대경로를 뺀 `4_lecture/lectures.json`, 강의 mp4이고 입력 PPTX·대본·씬 폴더는 가져오지 않는다. 복사는 `JOBS_DIR/.register-<id>`(작업 목록에 안 보이는 이름)에서 끝낸 뒤 이름을 바꿔 한 번에 나타나게 하고, 실패하면 지운다.
- `job.json`에 `kind: "example"`과 표시 이름을 적는다. 예시도 `MAX_STORED_JOBS`에는 센다.

#### 웹 화면 (`src/`, 2026-10-21)

한 페이지이고 상태에 따라 영역이 바뀐다. 기존 React + Vite 시제품 위에 만들었고 의존성은 늘리지 않았다 (`react`, `react-dom`, 개발용 `vite`, `oxlint` 그대로, 테스트는 Node 내장 러너).

| 영역 | 파일 | 보여 주는 것 |
|------|------|--------------|
| 업로드 | `components/UploadPanel.jsx` | `.pptx` 선택(드래그 앤 드롭 포함), 파일 이름·크기, 확장자·상한 초과를 `/api/config` 값(`max_upload_mb`, `extensions`)으로 즉시 안내, "영상 만들기". `config.mode`가 `mock`이면 "이 서버는 mock 모드: 소리가 없고 대본은 템플릿 문장입니다" 표시 |
| 진행 | `components/ProgressPanel.jsx` | `/api/jobs/{id}`를 2초마다 폴링. 단계 4개(PPT 읽기, 씬 만들기, 대본, 영상 만들기)를 대기/진행 중/완료/실패 글자로 표시, 영상 만들기는 씬 진행(예: 3/7)과 경과 시간. 실패하면 오류 식별자와 "다시 시도"(같은 파일을 다시 올린다. 새로고침으로 파일을 잃었으면 업로드 화면으로). 429 `busy`는 "다른 작업이 실행 중입니다, 잠시 후 다시 시도하세요" |
| 결과 | `components/ResultPanel.jsx` | 강의 목록(n강, 길이, 씬 수, 섹션 이름), 선택한 강의를 `<video controls>`로 재생, 요약(슬라이드 수·건너뛴 수·경고 수·템플릿 종류와 개수·테마 색 개수), "새 PPT 올리기". 예시면 배지 |
| 예시 결과 | `components/ExamplesPanel.jsx` | "예시 결과 (진짜 음성, 미리 만든 영상)" 목록. 항목마다 "웹이 만든 것이 아님" 배지, 같은 결과 영역에서 재생 |
| 최근 작업 | `components/RecentJobs.jsx` | `GET /api/jobs` 중 `kind: upload`. 선택하면 그 작업으로 이동 |
| 흐름 | `App.jsx` | 상태와 폴링만 (모양 없음). `job_id`를 URL 해시 `#job=<32자 hex>`에 반영해 새로고침해도 돌아온다 (형식이 다른 해시는 무시) |
| 서버 호출 | `api.js` | `fetch`는 이 파일에서만. 오류는 서버의 짧은 식별자를 담은 `ApiError` |
| 순수 함수 | `lib/format.js`, `lib/format.test.js` | 단계 계산, 시간·크기 표시, 파일 검사, 해시 파싱 (`npm test`) |
| 스타일 | `styles.css` | 아래 규칙 |

기존 시제품에서 재사용: `index.html`, `main.jsx`(CSS import만 변경), 포트 3007 strictPort 설정, `npm run dev/build/lint` 스크립트. **제거**: 기존 `App.jsx`의 입력·미리보기·최종 가짜 화면, `mockData.js`(가짜 슬라이드), `App.css`, `index.css`(색을 직접 쓴 스타일). 이유는 AI 호출 없이 화면만 오가던 목업이라 실제 흐름과 충돌하고, 대본 편집·"자가진단" 같은 아직 없는 기능을 있는 것처럼 보여 주기 때문이다 (Wireframe의 검토·수정 화면은 부분 수정 구현 때 다시 만든다).

**스타일 규칙**: 색·글자 크기·간격·반경·폭은 `styles.css` 맨 위 `:root` 변수에만 정의한다. 컴포넌트(`.jsx`)에는 색, 크기, `style=` 속성을 쓰지 않고 클래스 이름만 쓴다. 팀원이 화면 하나를 맡으면 그 컴포넌트 파일과 `styles.css`의 같은 이름 구획(`/* ---- UploadPanel ---- */` 등)만 고치면 된다. 접근성 기본: 모든 조작은 `button`, 진행 상태는 색이 아니라 글자("진행 중")로도 표시, 오류는 `role="alert"`, 영상은 `controls`.

개발 서버는 Vite proxy로 `/api`를 `http://127.0.0.1:8000`(환경변수 `API_TARGET`으로 바꿈)에 넘기므로 브라우저는 같은 출처만 부르고 CORS 설정이 필요 없다. 포트는 3007 고정이고 다른 포트는 `npm run dev -- --port 3008`.

```bash
# 터미널 1: API 서버 (저장소 루트에서)
cd server && .venv/bin/python -m api.serve              # 127.0.0.1:8000
# 터미널 2: 웹 (처음 한 번 npm install)
npm run dev                                              # 3007. 점유 중이면 npm run dev -- --port 3008
# VS Code 아래 Ports 탭에서 3007(또는 쓴 포트)만 전달하고 http://localhost:3007 을 연다. 8000은 전달할 필요 없다.
npm test && npm run lint && npm run build
```

#### 상태 키

작업 폴더의 `status.json`이 원천이다 (11-5 표 그대로: `state`는 `pending|running|done|failed`, `stage`는 `import|scenes|script|lecture`, 단계별 `state, started_at, finished_at, scene_count, warning_count, error, inputs_key, reused`). 응답에서는 `input_sha256`, `input_name`을 뺀다. API가 추가로 정하는 `error` 코드는 `interrupted`(서버가 재시작되며 끊긴 작업)뿐이고, 파이프라인 밖의 예외는 `unexpected_error`다. `progress`는 이 프로세스 메모리에만 있다 (`{stage, state, scene, scene_count}`).

#### 저장 방식 (DB 없음)

```
<JOBS_DIR>/<job_id: uuid4 hex 32자>/
  input.pptx            업로드 (이름 고정)
  job.json              {display_name(80자, 제어문자·경로 제거), created_at, kind?}  ← 표시용 원본 이름은 여기에만. kind 는 예시("example")만 적고 없으면 upload
  status.json           파이프라인이 단계마다 원자적으로 갱신 (업로드 직후 API가 pending으로 먼저 만든다)
  1_import 2_scenes 3_script 4_lecture deck_result.json
```

DB를 쓰지 않는 이유: 상태의 원천이 이미 `status.json`이고, 작업 하나가 폴더 하나라 정리(`rm -r`)와 디버깅이 단순하며, 동시 실행이 1개라 쓰기 경합이 없다. 한계: 목록은 폴더를 훑어 읽는다(최대 `MAX_STORED_JOBS`개라 문제 없음), 사용자별 구분·검색 없음. 사용자와 프로젝트 개념이 필요해지면 `core/models.py`의 DB로 옮긴다.

#### 실행과 동시성

- **스레드**로 `run_deck_to_video`를 부른다. 무거운 렌더는 이미 Remotion 자식 프로세스(`npx remotion render`)라 파이썬 스레드는 기다리기만 하고, 같은 프로세스에서 `on_progress`로 진행을 받는다. 프로세스 분리는 강제 취소가 필요할 때 이득인데, 이 데모에는 취소가 없다.
- 동시 실행 상한은 **메모리의 슬롯**(`MAX_RUNNING_JOBS`)이다. 가득 차면 큐에 쌓지 않고 429 `busy`를 돌려준다 (큐는 서버 재시작 때 사라지고 "얼마나 기다려야 하는지" 문제가 생겨 거절이 더 단순하다). 본문을 읽기 전에 한 번, 시작 직전에 원자적으로 한 번 확인한다. 그래서 **프로세스 하나(`workers=1`)로만 실행한다.**
- 서버가 시작될 때(lifespan) `pending`, `running`으로 남은 작업은 진행 중이던 단계를 `failed`(`error: interrupted`)로 바꾼다. 끊긴 작업은 자동 재시작하지 않는다.
- 서버를 끄면 스레드(daemon)가 사라지지만 이미 뜬 Remotion 자식 프로세스는 남을 수 있다 (알려진 한계).
- 정리: `python -m api.cleanup [--keep 50] [--days 7] [--apply]`. **등록한 예시 결과(`kind: example`)는 순위와 후보 모두에서 제외한다.** 최근 `keep`개 밖이면서 `days`일이 지난 폴더만 후보이고, 진행 중 작업, 이름 형식이 다른 폴더, 심볼릭 링크는 건드리지 않는다. `--apply`가 없으면 목록만 보여 준다. 서버가 스스로 지우지는 않는다.

#### 안전 규칙

| 규칙 | 동작 |
|------|------|
| 항상 mock | 러너가 `llm_mode="mock"`, `tts_mode="mock"`, `voice=None`을 고정해 넘기고 provider를 직접 주입하지 않으며, 키가 없는 `DeckSettings`를 넘긴다 (환경변수에 키가 있어도 파이프라인에 가지 않는다). `ApiSettings`에는 키 필드가 없다 |
| llm/tts/voice 거절 | 요청 본문의 `file` 외 모든 필드와 모든 쿼리 문자열은 **무시하지 않고** 400 `unsupported_param`. 작업 폴더도 만들지 않는다 |
| real | **2단계로 연다** (`server/api/real_run.py`, 흐름에 중립. 흐름 B는 승인 전 목차, 흐름 A는 끝난 mock PPT 작업에서 `api/deck_real.py`). ① `real-estimate`: `WEB_ALLOW_REAL=1`과 `X-Admin-Token`(상수 시간 비교, 틀리거나 없으면 같은 401)이 맞아야 하고, 서버 환경의 키 둘과 `ELEVENLABS_DEFAULT_VOICE_ID`가 있어야 한다(없으면 503 `real_not_configured`, 호출 0회). 승인 전 목차를 임시 폴더에 복사해 거기서만 승인한 뒤 파이프라인 `dry_run`으로 예상을 계산한다. ② `real-approve`: 해시를 같은 잠금 안에서 다시 계산해 다르면 409 `estimate_changed`. 해시 = `HMAC-SHA256(관리자 토큰, {작업 id, 흐름, outline.md·outline.json·sources.json 지문, 오늘 날짜와 누적, 예상 숫자, 씬·글자·토큰 상한, 모델, 보이스 ID})`라 목차 수정, 날짜 변경, 다른 작업의 예약이 있으면 무효가 된다. 파이프라인에는 `yes=False`와 `confirm`(실행 직전 파이프라인의 예상이 사람이 본 숫자와 같을 때만 True)을 넘겨 확인 단계를 우회하지 않는다. 상한은 씬 12·글자 2500(파이프라인 기본값)과 하루 6000자이고 넘으면 estimate 단계에서 400 `estimate_exceeded`다. 작업 슬롯은 하나(`busy` 429), 같은 작업은 승인 잠금과 `not_in_review`로 두 번 시작되지 않는다. 정산: 성공하거나 음성 단계에 들어간 뒤 실패하거나 서버가 끊기면 예약을 유지하고, 음성 전에 실패하거나 시작하지 못하면 환불한다. `python -m api.real_run --show`는 오늘의 예약·남은 글자를 숫자로만 보여 준다. 키·토큰·보이스 ID는 응답, 로그, `status.json`, `job.json`에 쓰지 않는다. 진짜 음성 결과의 대본 수정은 `WEB_REAL_AUTO`가 꺼진 서버에서는 `real_edit_not_supported`이고 켜진 서버에서만 열린다(위 "진짜 음성 영상의 대본 수정"). 갤러리 목록 행의 `mode`가 `real`이다 (숨기지 않고 라벨만). 화면 입력칸은 아직 없다(curl). **`WEB_REAL_AUTO`가 꺼져 있으면 PPT 업로드(`POST /api/jobs`)와 기존 `approve`는 항상 mock**이고, 흐름 A의 real은 업로드가 아니라 끝난 mock 작업에서만 시작한다 |
| 업로드 검증 | 확장자 `.pptx`(대소문자 무시), 크기 상한(읽는 도중에 끊는다: Content-Length가 없거나 거짓이어도), `PK\x03\x04` 시그니처, zip 구조(`[Content_Types].xml`, `ppt/presentation.xml`), 항목 5000개 이하, 해제 총 크기 상한, 슬라이드 수 상한. 실패하면 폴더를 지우고 짧은 코드로 거절 |
| 파일 이름 | 저장에 쓰지 않는다 (`input.pptx` 고정). 표시용은 경로 부분과 제어문자를 지우고 80자로 줄여 `job.json`에만 저장 |
| 경로 | `job_id`는 `^[0-9a-f]{32}$`가 아니면 404. 폴더가 심볼릭 링크이거나 `JOBS_DIR`의 직접 하위가 아니면 404. 영상은 `lectures.json`의 n번째 항목의 파일 이름(`[A-Za-z0-9_.-]+\.mp4`)만, `n`은 `[0-9]{1,3}`이고 범위 안일 때만, 심볼릭 링크와 `4_lecture` 밖은 거절. 작업이 `done`일 때만 |
| 응답 | 절대경로, 키, 대본, 슬라이드 본문·글머리, 입력 해시, `lectures.json` 원본을 내보내지 않는다 (테스트가 슬라이드·대본 문자열과 대조. 예외는 섹션 이름뿐). 알 수 없는 예외는 `internal_error`만 돌려주고 메시지는 남기지 않는다 |
| CORS | 허용 출처는 `CORS_ORIGINS`뿐, 메서드 GET/POST, 헤더 Content-Type, 자격증명 없음, `*`면 시작 거부. `X-Content-Type-Options: nosniff`, `Cache-Control: no-store` |
| 속도 제한 | IP당 분당 `UPLOAD_RATE_PER_MIN`회 (메모리). 프록시 뒤에서는 모든 요청이 같은 IP로 보이므로 프록시에서 따로 제한한다 (`X-Forwarded-For`는 믿지 않는다) |
| 로그 | 작업 ID와 예외 클래스 이름만. 파일 이름, PPT 내용, 예외 메시지는 남기지 않는다. uvicorn 접근 로그는 끈다 |

#### 외부 공개 시 최소 조치

이 서버는 **로그인이 없다.** 개발 서버 밖(인터넷)에 열려면 최소한: ① 앞에 리버스 프록시(HTTPS)를 두고 접근 토큰이나 IP 제한을 건다, ② 프록시에서 본문 크기와 요청 속도를 한 번 더 제한한다, ③ `API_HOST`는 그대로 두고 프록시만 외부에 연다, ④ `JOBS_DIR`의 디스크 여유와 정기적인 `api.cleanup`을 관리한다, ⑤ 업로드된 PPT는 저작권 자료일 수 있으므로 공개하지 않는다. 개발 중에는 CORS보다 **Vite proxy**(`/api` → `127.0.0.1:8000`)가 더 안전하고 단순하다: 브라우저는 같은 출처만 부르므로 CORS 허용 목록이 필요 없고 서버 포트를 밖에 열지 않아도 된다 (웹 화면 PR에서 `vite.config.js`에 추가했다. 아래 "웹 화면").

#### 알려진 한계

- 인증, 사용자 구분, 작업 취소, 재시작 시 자동 이어 하기가 없다 (끊긴 작업은 `interrupted`로 실패 처리하고 다시 올려야 한다).
- 동시 실행 상한과 속도 제한은 프로세스 메모리 기준이라 `--workers 2` 이상이면 깨진다.
- 슬라이드 60장이면 mock이어도 렌더가 수십 분 걸릴 수 있고(good_deck 7장·강의 232초에 약 3분) 중간에 시간 제한은 없다.
- `progress`는 실행 중인 프로세스의 메모리에만 있다. 서버를 다시 띄우면 `status.json`의 단계 상태만 남는다.
- 영상 파일은 서버가 만든 mock 음성(MockTTS)이다. 진짜 음성·대본은 흐름 B의 관리자 경로(`real-estimate`, `real-approve`)로만 만들 수 있고, PPT 업로드(흐름 A)는 아직 mock만이다.

### 11-7. 참고 자료 읽기 `sources` (`server/pipeline/sources.py`, `server/media/source_parse.py`, 2026-10-23)

기업과 정한 "주제와 참고 자료를 넣으면 AI가 PPT와 영상까지 만든다"의 첫 단계. 참고 자료를 읽어 **나중에 목차와 장면이 출처로 가리킬 수 있는 조각**으로 정리한다. 외부 호출 없음. 목차·대본 만들기는 범위 밖(다음 PR). 기존 PPT 경로(`import_`, `slides_to_scenes`)는 건드리지 않는다 (good·bad·ch8·api_adult 출력 바이트 동일 확인).

```bash
server/.venv/bin/python -m pipeline.sources <파일...> --out <dir> [--root <dir>]   # → <dir>/sources.json
```

`--root`(기본: 저장소 루트) 밖의 파일은 읽지 않는다. 읽은 자료가 하나도 없으면 종료 코드 1.

#### 형식과 조각 나누기

| 형식 | 읽는 법 | 구역(항상 끊는 경계) | `heading` | `loc` |
|------|---------|----------------------|-----------|-------|
| TXT | UTF-8(BOM 허용) → CP949 → EUC-KR 순서. 쓴 인코딩은 `encoding`, UTF-8 이 아니면 `encoding_fallback` 경고. NUL 이 있으면 글 파일이 아님 | 한 줄짜리 짧은 문단(40자 이하, `.?!,:;…。`로 끝나지 않음)을 제목으로 봄 | 그 제목 (본문 없는 '제목'은 글로 남김) | `line` |
| Markdown | TXT 와 같은 디코딩 | `#`~`######` 제목 줄 (코드 블록 안은 제외) | 상위 제목을 ` > `로 이은 경로 | `line` |
| PDF | `pdfinfo`로 쪽 수, `pdftotext -enc UTF-8`(기본 읽기 순서 모드, 셸 없이, 30초 제한). `\f`로 쪽 구분 | 쪽 | 쪽 첫 줄이 제목처럼 보이면 | `page` |
| PPTX | 웹 업로드와 같은 `validate_pptx`(PK 시그니처, zip 항목 수, 해제 총 크기, 슬라이드 수. 상한은 `ApiSettings`) 후 `media.pptx_parse.parse_pptx` | 슬라이드마다 본문(`origin: body`, 표는 행마다 ` \| `로 이음)과 노트(`origin: notes`) | 화면에서 가장 위에 있는 글 요소의 첫 줄 | `slide` |

- 구역 안에서는 빈 줄로 문단을 나누고 순서대로 **800자**까지 묶는다(문단 사이 빈 줄 하나). 800자를 넘는 문단은 문장 끝(`.?!` 뒤 공백)에서 자르고, 그래도 긴 문장은 800자에서 자른다. 문장 사이 공백은 원문 그대로이고 자른 자리의 앞뒤 공백만 뗀다.
- 원문 글자는 고치지 않는다 (줄 끝 공백과 줄바꿈 문자 `\r\n`만 정리). MD·TXT 의 제목 줄은 조각 글에 넣지 않고 `heading`에 둔다. PDF·PPTX 는 글을 그대로 두고 `heading`은 이름표다.
- 짧은 조각을 따로 합치지 않는다. 구역 안에서는 순서대로 꽉 채우므로 짧은 조각은 구역 경계(제목·쪽·슬라이드)에서만 생기고, 경계를 넘어 합치면 출처가 흐려진다.

#### `sources.json`

```json
{ "version": 1,
  "limits": {"max_files": 10, "max_file_bytes": {"txt": 2097152, "md": 2097152, "pdf": 31457280, "pptx": 31457280},
             "max_total_chars": 50000, "chunk_max_chars": 800, "pdf_max_pages": 200, "scan_min_chars_per_page": 20},
  "total_chars": 8055,
  "sources": [{
    "id": "sd9c7d9aa", "file": "security_rules.md", "kind": "md", "sha256": "…", "encoding": "utf-8",
    "truncated": false, "char_count": 1850,
    "chunks": [{"id": "sd9c7d9aa:l20:1", "loc": {"line": 20}, "heading": "모래시계소프트(가상) 정보 보안 수칙 > 2. 계정과 비밀번호 > 2.2 비밀번호 바꾸기와 전달",
                "origin": "body", "text": "…", "char_count": 200}]
  }],
  "warnings": [{"code": "encoding_fallback", "file": "security_rules_cp949.txt", "source": "s0d3a1be9", "detail": "…"}] }
```

| 필드 | 뜻 |
|------|----|
| 자료 `id` | `"s"` + 파일 바이트 sha256 앞 8자리. 이름·입력 순서가 바뀌어도 같고, 내용이 바뀌면 달라진다 (출처가 가리키는 글이 바뀐 것) |
| 조각 `id` | `{자료id}:{위치}:{순번}`. 위치 `p3`(PDF 쪽), `s5`(슬라이드), `l12`(TXT·MD 시작 줄). 순번은 같은 위치 안에서 1부터 (한 문단이 길어 잘리면 2, 3…, PPTX 노트는 보통 `:2`). 시각·난수를 쓰지 않아 다시 실행해도 같다 (`sources.json` 바이트 동일, 테스트) |
| `file` | 표시용 이름 (`api.uploads.display_name`: 경로 부분·제어문자 제거, 80자). 경로는 남기지 않는다 |
| `kind` | `txt` / `md` / `pdf` / `pptx` (확장자 기준) |
| 형식별 | `encoding`(TXT·MD), `pages`(PDF 전체 쪽 수), `slides`(PPTX) |
| `truncated` | 전체 글자 상한으로 이 자료의 뒤쪽 조각이 빠졌는지 |
| `char_count` | 조각 글의 `len` (공백·줄바꿈 포함). 자료는 조각 합, `total_chars`는 전체 합 |
| 순서 | `sources`는 입력 순서, `chunks`는 원문 순서 |

#### 상한과 경고 코드 (조용히 버리지 않는다)

| 코드 | 언제 | 결과 |
|------|------|------|
| `too_many_files` | 파일 10개 초과 | 입력 순서로 앞 10개만. `file`에 빠진 이름들 |
| `path_rejected` | 심볼릭 링크, 일반 파일이 아님(폴더·없음), `--root` 밖으로 풀리는 경로 | 건너뜀 |
| `unsupported_kind` | `.txt .md .markdown .pdf .pptx` 밖 | 건너뜀 |
| `file_too_large` | TXT·MD 2MB, PDF·PPTX 30MB 초과 | 건너뜀 |
| `duplicate_source` | 앞 자료와 바이트가 같음 | 건너뜀 (`detail`에 앞 자료 이름) |
| `encoding_fallback` | TXT·MD 가 UTF-8 이 아님 | 읽음 (`encoding` 기록) |
| `decode_failed` | 세 인코딩 모두 실패, 또는 NUL 포함 | 건너뜀 |
| `empty_source` | 읽을 글이 없음 (빈 파일, 공백만, 글 없는 PPTX) | 건너뜀 |
| `pdf_unreadable` | `%PDF-` 시그니처 없음, `pdfinfo`·`pdftotext` 실패·없음·30초 초과 | 건너뜀 |
| `pdf_no_text` | 쪽당 평균 글자(공백 제외) 20자 미만 = 스캔본으로 보임 (OCR 없음) | 건너뜀 |
| `pdf_pages_truncated` | 200쪽 초과 | 200쪽까지만 읽음 |
| `pptx_invalid` | `validate_pptx` 실패. `detail`은 웹과 같은 코드(`not_a_pptx`, `zip_too_large`, `too_many_slides`) | 건너뜀 |
| `total_chars_truncated` | 전체 5만 자를 넘기는 첫 조각 | 그 조각부터 그 자료의 나머지를 넣지 않음. `chunk`에 첫 빠진 조각 id, `detail`에 빠진 조각 수·글자 수 |
| `source_skipped_limit` | 전체 상한에 닿은 뒤의 자료 | 건너뜀 |

경고는 `{code, file, source, [chunk], detail}`. 파일 단계에서 거절돼 id 가 없으면 `source`는 `null`.

#### 시험 자료 (`samples/sources/`, 직접 쓴 가상 회사 자료)

| 파일 | 내용 |
|------|------|
| `security_rules.md` | 모래시계소프트(가상) 정보 보안 수칙, 제목 6절. 회사만의 규칙: 비밀번호 90일·'모래톡' 전송 금지·'모래금고', 노란 스티커 USB, 게스트망 `MS-GUEST`, 파쇄함 B(파란 뚜껑), 외부 메일 제목의 팀장 승인 번호, 30분 안 내선 7700 신고 |
| `security_rules_cp949.txt` | 위 내용 일부 요약, CP949 저장 |
| `security_rules.pdf` | 위 MD 를 절마다 한 쪽(7쪽)으로 만든 글 있는 PDF. 만드는 법: `server/.venv/bin/python server/scripts/make_sample_pdf.py` (python-pptx 로 A4 세로 슬라이드를 만들고 Impress 로 PDF. 서버 LibreOffice 에 Writer 가 없어서) |

테스트(`tests/test_sources.py`)의 영문 PDF·스캔본 흉내 PDF 는 테스트 안에서 작은 PDF 를 직접 써서 만든다 (의존성·바이너리 없음). `pdftotext`가 없으면 PDF 테스트는 건너뛴다.

#### 알려진 한계

- LibreOffice 로 만든 한글 PDF 는 `pdftotext`가 한글과 문장부호·숫자 사이에 공백을 넣는다 ("규정이다 .", "12 자"). 한 글꼴(NanumGothic)로 맞춰도 같다. 원문 보존 원칙에 따라 고치지 않고 읽힌 그대로 둔다. 같은 내용이어도 PDF 의 `char_count`가 MD 보다 크다.
- 스캔본 PDF 는 OCR 없이 건너뛴다. 이미지·도형 속 글자, PPTX 의 그림 속 글자도 읽지 않는다.
- TXT 의 제목 판정은 휴리스틱이다 (짧은 한 줄 문단). 틀려도 글은 `heading`이나 본문 어딘가에 남는다.
- EUC-KR 바이트는 상위 집합인 CP949 로 먼저 읽히므로 `encoding`이 `euc-kr`로 기록되는 경우는 사실상 없다 (같은 글).
- HWP, DOCX 는 지원하지 않는다 (`unsupported_kind`).

### 11-8. 강의 목차 `outline` (`server/pipeline/outline.py`, `server/pipeline/outline_md.py`, `server/prompts/outline.md`, 2026-10-23)

주제와 참고 자료 조각(11-7)으로 강의 목차를 만들고, 사람이 확인하고 고친 뒤 승인한다. 장면·영상 만들기와 웹 화면은 범위 밖(다음 PR). 기존 경로는 건드리지 않는다 (good·bad·ch8 의 `import_`·`slides_to_scenes`·`script_gen` mock 출력, `slides_example` 대본, `sources.json` 45개 파일 바이트 동일 확인).

```bash
cd server
.venv/bin/python -m pipeline.outline --topic "…" [--sources <sources.json>] [--audience "…"] [--minutes 5] --out <dir> [--llm mock|real] [--dry-run] [--yes] [--replay] [--force]
.venv/bin/python -m pipeline.outline_md apply <dir>/outline.md [--sources <sources.json>] [--out <dir>] [--approve --by 이름]
.venv/bin/python scripts/check_outline_rules.py <dir>/outline.json <sources.json> [--rules ../samples/sources/expected_rules.json]
```

#### 분량 (설명형 장면 하나 약 25초, 핵심 내용 하나 = 장면 하나)

`P = round(분 × 60 / 25) − 2`(도입·정리 장면 몫, .5 는 올림), `S = ceil(P / 4)`를 2~5로 자름. 위반은 전체 P±1 밖, 섹션 수 S±1(2~5 안) 밖, 섹션마다 2~5개 밖. `--minutes`는 2~10 (4분을 넘으면 다음 단계에서 강의 여러 편이 된다).

| 분 | 2 | 3 | 4 | 5 | 8 | 10 |
|----|---|---|---|---|---|----|
| 핵심 내용 P | 3 | 5 | 8 | 10 | 17 | 22 |
| 섹션 S | 2 | 2 | 2 | 3 | 5 | 5 |

#### `outline.json` (기준 데이터)

`{version, topic, title, audience, minutes, grounding: "sources"|"ai_knowledge", sources_ref: {file, sha256}|null, budget, objectives[], sections[{id:"S1", title, points[{id:"S1.P1", text, sources[조각 id]}]}], warnings[{code, where, detail}], review: {status: "draft"|"approved", content_sha256, by}, llm: {mode, model, calls}}`. id 는 위치 순서로 매긴다 (사람이 고치면 다시 매김). 자료가 없으면 `sources:[]`, `grounding:"ai_knowledge"`, outline.md 에 `[출처 없음(AI 지식)]`.

#### 검증과 재요청 (CLAUDE.md 5번과의 차이)

CLAUDE.md 5번은 "실패 시 1회 재요청 후 에러 상태"다. 이 단계는 **JSON·스키마 오류만 에러로 중단**하고, 나머지는 재요청 뒤에도 남으면 **경고로 남겨 사람이 outline.md 에서 본다**(2026-10-23 결정). 목차는 승인 전에 사람이 반드시 읽는 단계라서, 중단보다 무엇이 틀렸는지 보여 주는 편이 낫다고 봤다. 승인 단계에서 없는 조각 id 는 막는다.

| 코드 | 검사 | 재요청 | 남으면 |
|------|------|--------|--------|
| `invalid_json` | JSON·스키마(빈 제목·목표·섹션·핵심 내용 포함) | 1회 | 두 번 다 JSON 이 아니면 중단(`errors.json`, 목차 파일 안 씀). 2차만 JSON 오류면 1차 응답을 쓰고 `retry_invalid_json` 경고 |
| `unknown_source_id` | 자료에 없는 조각 id | 1회 | 그 id 를 빼고 경고 |
| `point_no_source` | 자료가 있는데 출처 없는 핵심 내용 | 1회 | 경고 |
| `point_ungrounded` | 인용 조각 글에 없는 강한 낱말: 숫자(뒤 단위 한 글자까지, "3분"≠"5분"), 따옴표 안 낱말(20자 이하), 영문 표기(`MS-GUEST`) | 1회 | 경고 |
| `budget_points`, `budget_sections`, `budget_per_section` | 분량 | 1회 | 경고 |
| `point_weak_grounding` | 한글 낱말(조사 뗌, 2자 이상)이 인용 조각에 있는 비율 50% 미만 | 안 함 | 경고 |
| `point_too_long` | 핵심 내용이 60자 초과이거나 두 문장 이상 (다음 단계 화면 문장: 한 줄 약 30자, 최대 2줄) | 안 함 | 경고 |

- 비교는 양쪽에서 공백과 Markdown 강조 기호(`*`, `` ` ``)를 지우고 한다. pdftotext 의 "규정이다 .", "5 개"도 맞는 것으로 본다. 영문은 대소문자 무시.
- 잘림·입력 상한·API 오류(`LLMError`)는 재요청 없이 중단(`errors.json`에 `llm_error`와 status·error_type·request_id 만).
- **한계**: 낱말 점검은 "글자가 있는지"만 본다. 조각에 있는 낱말로 뜻을 바꾼 문장("90일마다 바꾸지 않는다")이나 다른 조각의 숫자를 섞은 것은 못 잡는다. 사람이 outline.md 의 발췌 줄과 비교해야 한다.

#### 사람 확인 (`outline.md` → `outline.json`)

- outline.md 를 고치게 한다(읽기 쉽고, 틀리면 줄 번호로 알려 줄 수 있음). 기준 데이터는 outline.json.
- 형식: `# 제목`, `- 주제/대상/분량: …`, `## 학습 목표` + `- 목표`, `## 번호. 섹션 제목` + `- 한 문장 [조각id, …]`. `>`로 시작하는 줄(출처 발췌: 파일·위치·제목·핵심 낱말 근처 60자, ⚠ 경고), `<!-- -->` 한 줄 주석, `근거`·`확인` 줄은 보기용이라 무시한다.
- `apply`는 형식이 틀리면 `outline.md:12: …`로 모든 오류를 알리고 아무것도 쓰지 않는다(종료 코드 1). 맞으면 검증(재요청 없음)을 다시 돌려 outline.json 과 정리된 outline.md 를 다시 쓴다 (번호 다시 매김, 발췌·경고 새로 고침, `llm` 정보는 이어 감).
- outline.md 에 `근거: … (sha256 앞 12자리)`가 있으면 같은 sources.json 을 `--sources`로 줘야 한다 (다르면 거절).
- `pipeline.outline`은 `<out>/outline.md`가 이미 있으면 덮어쓰지 않는다(`--force`). 사람이 고친 내용을 지키기 위해서다.

#### 확인 완료 (승인)

- `apply --approve --by 이름` → `review = {status:"approved", content_sha256, by}`. 해시는 `topic, title, audience, minutes, grounding, sources_ref, objectives, sections`의 정렬 JSON sha256 (warnings·review·llm 제외). 없는 조각 id 가 있으면 승인하지 않는다. 다른 경고는 승인할 수 있다 (사람이 보고 판단).
- `--approve` 없이 apply 하면 다시 `draft`.
- 다음 단계 입구 `outline_md.load_approved_outline(path, sources_path)`: draft, 승인 뒤 내용 변경(해시 불일치), 다른 sources.json 이면 `OutlineNotApproved`.

#### 비용과 안전

- 자료 전체가 프롬프트에 들어간다: 조각마다 `[조각 id] (파일 · 위치 · 제목)` + 본문. 상한은 이 단계에서만 `Settings.llm_outline_max_input_chars`(기본 60,000자 = 자료 상한 5만 + 지시문)와 `llm_outline_max_tokens`(기본 4,000; 전체 기본 600으로는 목차 JSON 이 잘림). `make_outline_llm()`이 이 값으로 `ClaudeLLM`을 직접 만들고, 전체 `LLM_MAX_INPUT_CHARS`(4000)·`LLM_MAX_TOKENS`(600)는 그대로다. `--max-input-chars`로 실행마다 바꿀 수 있다.
- 순서: 프롬프트 조립 → 예상 출력 → 상한 초과면 호출 0회로 중단 → y/N 확인(`--yes`가 없고 터미널이 아니면 호출 0회) → 호출. 캐시는 `ClaudeLLM`의 `tmp/llm_cache`(재요청은 프롬프트가 달라 따로). `--replay`는 캐시만 쓴다.
- `--dry-run`: 실제 프롬프트 글자 수, 재요청 때 글자 수(1차 + 예상 출력 + 1500자), 예상 토큰(**글자당 0.7~1.0 토큰으로 본 추정. 한국어 실측 전**), 호출 1회(최대 2회), 모델별 비용 범위(최소 = 1회·예상 출력, 최대 = 2회·출력 `max_tokens`). 외부 호출 0회, 파일 안 씀.
- 샘플(`samples/sources/` 3개, 27조각 4,344자, 5분): 프롬프트 7,352자, 입력 약 5.1~7.4k 토큰, 출력 약 1.1~1.6k 토큰, Haiku 약 $0.001~0.006, Sonnet 약 $0.02~0.12 (추정). 세 파일이 같은 내용이라 입력이 약 3배다.

#### mock (결정적)

자료의 조각을 문장(10자 이상)으로 나눠 원문 순서로 늘어놓고 P개를 고르게 뽑는다(`i × (n−1)/(P−1)` 반올림). 문장은 60자에서 공백 기준으로 자르고 그 조각 id 를 출처로 쓴다. 섹션은 S개로 고르게 나누고 첫 핵심 내용의 제목 경로 둘째 단계(번호 뗌)를 섹션 제목으로 쓴다. 자료가 없으면 "주제의 핵심 내용 k"로 채운다. 같은 입력이면 outline.json·outline.md 바이트가 같다(테스트). 고르게 뽑을 뿐 중요한 규칙을 고르지 않으므로 샘플 mock 은 회사 규칙 8개 점검에서 0/8 이다 (점검 스크립트 확인용이 아님).

#### 회사 규칙 8개 점검 (`scripts/check_outline_rules.py`, `samples/sources/expected_rules.json`)

규칙마다 낱말 묶음(모든 묶음에서 하나 이상, 공백 무시)을 담은 핵심 내용이 있고(가), 그 핵심 내용이 인용한 조각에도 같은 낱말이 있으면(나) PASS. (가)만이면 `SOURCE_MISMATCH`, 없으면 `MISSING`. 인용 조각에 없는 숫자(지어낸 숫자 후보)도 출력한다. 8번(30분·7700)은 `유출|사고|신고`도 요구해 2.3 계정 잠금(30분·7700)과 구분한다. 모두 PASS 이고 지어낸 숫자 후보가 없으면 종료 코드 0.

### 11-9. 목차 → 설명형 장면 → 영상 (`server/pipeline/outline_to_scenes.py`, `server/pipeline/outline_to_video.py`, `server/prompts/scenes_from_outline.md`, 2026-10-23)

승인된 목차(11-8)로 설명형 장면을 만들고 기존 대본(11-3)·음성·렌더·강의 조립으로 영상까지 잇는다. PPT 파일 내보내기와 웹 화면은 범위 밖. 기존 경로는 그대로다 (good·bad·ch8 의 classic·explainer `import_`·`slides_to_scenes`·`script_gen` mock 출력, `slides_example`·`explainer_example`·`templates_example` 대본, `sources`·`outline` mock 출력, `deck_to_video --dry-run` 출력 85개 파일 바이트 동일. 렌더러 diff 0).

```bash
cd server
.venv/bin/python -m pipeline.outline_to_scenes --outline <outline.json> --sources <sources.json> --out <dir> [--llm mock|real] [--dry-run] [--yes] [--replay] [--max-input-chars N]
.venv/bin/python -m pipeline.outline_to_video --outline <outline.json> --sources <sources.json> --out <dir> [--llm mock|real] [--tts mock|real --voice ID] [--max-scenes 12] [--max-chars 2500] [--allow-length-warning] [--dry-run] [--yes]
.venv/bin/python scripts/check_video_rules.py <outline_to_video --out 폴더> <sources.json> [--rules ../samples/sources/expected_rules.json]
```

- 입구는 `outline_md.load_approved_outline` 하나다: 확인 안 됨(draft), 승인 뒤 내용 변경(해시 불일치), 다른 sources.json 이면 `OutlineNotApproved`로 거절한다. 자료로 만든 목차(`grounding: "sources"`)는 `--sources`가 필수다 (대본 근거 글이 필요).
- 출력: `scenes_input.json`(`script_gen` 입력 그대로), `plan.json`(장면마다 role, 템플릿, 만든 방식 `rule|rule_fill|llm|llm_retry|fallback`, 핵심 내용 id, 인용 조각 id, 아이콘, `source_text` 글자 수, 경고 코드. 화면 글·자료 본문 없음), 실패 시 `errors.json`.
- `outline_to_video` 폴더: `1_scenes`, `2_script`, `3_lecture`, `status.json`(입력 키 = 목차 승인 해시 + sources sha256), `video_result.json`. 같은 `--out`이면 끝난 단계를 재사용하고, 다른 목차·자료로 만든 폴더는 거절한다(`input_mismatch`).

#### 장면 구성 (2026-10-23 결정: 섹션 구분 장면 없음, 덱당 1회 호출)

| 장면 | 규칙 | `target_chars` |
|------|------|----------------|
| 도입 `intro` | 섹션 목록 미리 보기: 섹션 2~4개이고 한도에 맞으면 `explain_fanout`(제목 = 강의 제목, hub = 주제, 항목 = 섹션 제목), 아니면 `explain_lines`(섹션 제목, 그다음 학습 목표) | 160 |
| 본문 `body` | 핵심 내용 1개 = 장면 1개(목차 분량이 장면 하나 25초로 짜여 있음). real 은 같은 섹션의 이웃한 핵심 내용 2~3개가 같은 대상이면 한 장면으로 묶을 수 있다 | 140 (묶으면 핵심 내용당 90, 최대 230) |
| 정리 `outro` | `explain_lines` 제목 "오늘의 정리", 학습 목표 최대 4개(안 맞으면 섹션 제목) | 170 |

- **섹션 구분 장면(`section_title`)은 만들지 않는다.** 어두운 섹션 화면을 넣으면 흰 설명형 화면과의 사이가 컷이 되고 옆으로 밀기 전환도 끊긴다. 섹션은 `section` 필드로만 남아 강의 나누기(섹션 우선)에 쓰인다. 도입은 첫 섹션, 정리는 마지막 섹션에 붙는다.
- theme 은 모두 `navy`, 전환은 `lecture.slide_flags`가 그대로 정한다 (모두 설명형이라 첫 씬만 들어오기 없음, 마지막 씬만 나가기 없음).
- mock 템플릿 규칙(결정적): 핵심 내용에 경고·금지 낱말(`않는다|말고|금지|잠긴다|의심|주의|경고` 등)이 있으면 `explain_callout`(badge "주의", tone warn), 아니면 `explain_lines` [핵심 내용 글]. 제목은 앞 네 낱말 안의 주제어("외부 USB는" → "외부 USB"), 없으면 섹션 제목. 아이콘은 `icon_pick.rule_icon`, 밑줄은 첫 따옴표 낱말·숫자·영문(2자 이상, 12자 이하). mock 은 fanout·flow·table 을 고르지 않는다 (나누기·비교는 real 만).
- real 템플릿 기준(프롬프트): 나열 lines, 하나에서 갈라짐 fanout, 순서 flow, 비교 table, 경고·주의 callout. 같은 템플릿이 세 장면 넘게 이어지지 않게. 코드는 세 번 이상 이어지면 경고(`template_repeat`)만 남긴다.

#### real: 호출과 검증

- 덱 하나에 한 번 호출(목차, 인용된 조각만, 아이콘 허용 목록 271개). 응답은 `{"scenes": [{role, points, template, title, bullets, <추가 필드>}]}`(Pydantic). 상한은 이 단계에서만 `llm_scenes_max_input_chars`(2만)·`llm_scenes_max_tokens`(8,000, 6,000 은 예상 출력 상한 5.9천 토큰과 가까워 올림). 전체 `LLM_MAX_INPUT_CHARS`(4000)는 그대로.
- 덱 구조는 코드가 지킨다(재요청 없음): 핵심 내용은 목차 순서로 정확히 한 번, 한 장면에 1~3개, 섹션을 넘지 않음. 핵심 내용이 3개를 넘는 장면은 버리지 않고 ≤3개씩 균등하게 나눈 칸들로 만들어(`scene_split`, 칸마다 원래 응답을 유지) 위반 `too_many_points` 로 문제 장면 재요청에 함께 넣는다(재요청이 없거나 실패하면 칸마다 `fallback_too_many_points`, 대신 쓰는 장면). 순서·섹션이 어긋난 장면은 버리고(`scene_dropped`) 빠진 핵심 내용·도입·정리는 규칙 장면으로 채운다(`point_missing`, `intro_missing`, `outro_missing`).

| 검사 | 재요청 | 남으면 |
|------|--------|--------|
| JSON·스키마 | 1회 (덱 전체) | 두 번 다 아니면 중단(`errors.json`). 2차 응답을 쓰면 장면 재요청은 없다(최대 2회) |
| 계약 `contract`: 템플릿, 항목 수, `check_explainer`(가장 작은 글자 단계로 들어가는지, 필수 필드, 모양) | 문제 장면만 모아 1회 | 그 장면만 `explain_lines` [핵심 내용 글]로 대신(`fallback_contract`). 묶은 장면이 안 맞으면 핵심 내용마다 한 장면, 한 문장이 2줄을 넘으면 가운데 띄어쓰기에서 두 문장으로. 그래도 안 되면 중단 |
| 근거 `ungrounded`: 화면 글(제목, 항목, hub, 열 이름, badge)의 숫자·따옴표 낱말·영문이 근거 글에 없음 (`outline.grounding_check`, 공백·`*`·`` ` `` 무시, 11-8 과 같은 규칙) | 문제 장면만 모아 1회 | 같은 방식으로 대신(`fallback_ungrounded`) |
| 아이콘 목록 밖, 밑줄이 문장에 없음 | 안 함 | null + `icon_unknown`, `mark_dropped`. 밑줄이 줄여 적은 말이면 문장 속 구간으로 바꾸고 `mark_snapped` (낱말이 모두 순서대로 있고 12자 이하일 때만) |
| 템플릿이 받지 않는 필드 | 안 함 | 빼고 `field_dropped` |
| 한글 낱말이 근거 글에 있는 비율 50% 미만 | 안 함 | `weak_grounding` |

- 근거 글: 본문 = 그 장면이 인용한 조각 + 승인된 핵심 내용 글 + 섹션 제목(사람이 승인한 목차 글도 근거로 본다). 도입·정리 = 인용된 모든 조각 + 목차 전체 글. badge 의 일반 낱말(주의, 중요, 핵심, 경고, 참고)은 점검에서 뺀다.
- 재요청 응답의 `points`가 바뀌면 쓰지 않고 대신 쓴다(`retry_points_changed`). 재요청 프롬프트에는 문제 장면의 핵심 내용, 근거 글, 이전 응답, 위반만 넣는다.

#### 출처 지키기 (대본 `source_text`)

- 본문 장면의 `source_text` = 인용 조각 글(인용 순서, 중복 제거, `>`·`**`·`` ` `` 제거, 공백 정리). 도입 = 강의 제목·학습 목표·섹션 제목, 정리 = 학습 목표·섹션별 핵심 내용.
- 상한 `SOURCE_TEXT_MAX_CHARS` = 1,200자. 대본 프롬프트(설명형 약 1.9천 자) + 재요청분이 전체 상한 4,000자 안에 들어간다(테스트: 상한 근거 글 + 재요청 프롬프트 < 4,000). 넘으면 조각을 통째로 넣다가 마지막 조각을 문장 경계에서 자르고 `source_text_truncated` 경고.
- 대본이 자료 밖 숫자를 말하는지는 `script_gen`이 검증하지 못한다(11-3 한계). `scripts/check_video_rules.py`가 화면 글·대본의 숫자 중 그 장면의 근거 글·화면 글에 없는 것을 "지어낸 숫자 후보"로 출력한다.

#### 안전장치 (`outline_to_video`, `deck_to_video`와 같음)

- 순서: 인자 확인 → 목차 승인 확인 → mock 장면으로 예상 → `--dry-run`이면 끝(외부 호출 0회, 파일 안 씀) → 출력 폴더 확인 → 상한(씬 `--max-scenes` 기본 12, 글자 `--max-chars` 기본 2,500, 장면 구성 프롬프트 상한) → y/N 확인(`--yes` 없고 비대화형이면 호출 0회, 종료 코드 2) → provider 생성 → 장면 → (real 이면 만든 씬 수를 다시 상한과 비교) → 대본 → (real 음성이면 실제 대본 글자 수를 다시 상한과 비교) → 음성·렌더·조립.
- 예상: Claude = 장면 구성 1회(최대 2회) + 대본 씬 수(최대 2배). ElevenLabs = 씬 `target_chars` 합. 씬 수·글자 수는 mock 장면 기준이라 real 에서 묶으면 줄어든다.
- `--allow-length-warning`은 `script_gen`에 그대로 넘긴다.

#### 회사 규칙 점검 (`scripts/check_video_rules.py`)

`check_outline_rules.py`와 같은 규칙 파일과 낱말 묶음 비교를 쓴다. 규칙마다 어떤 장면의 화면 글이나 대본(마커 제거)에 낱말 묶음이 모두 있고(가), 그 장면의 근거 글(인용 조각 + `source_text`)에도 있으면 PASS, (가)만이면 `SOURCE_MISMATCH`, 없으면 `MISSING`. 위치(화면, 대본, 화면+대본)와 지어낸 숫자 후보를 함께 출력한다. 모두 PASS 이고 후보가 없으면 종료 코드 0.

#### 첫 실호출 뒤 고친 것 (2026-10-23)

- 결과: 장면 구성은 통과(호출 2회: 1차 JSON 오류, 2차 사용. fanout 1, lines 5, flow 2, callout 5, table 1, 정리 장면 1개는 계약 위반으로 대신 씀). 대본 단계에서 씬 0(도입, fanout 섹션 3개)이 두 번 다 마커 1개(기대 3개)로 중단, ElevenLabs 0자.
- 원인: `section_title`용 지시가 섞인 것은 아니다(설명형은 `screen/markers:explain_fanout`을 받는다). `role:intro`의 "훅 다음 본론으로 이어 갑니다"가 목차 미리 보기 장면과 맞지 않았다. 정확히 4문장(훅 + 항목 3) 안에서 모델이 안내 문장 두 개("세 가지로 나눠 보겠습니다", "큰 틀부터")를 쓰고 첫 섹션을 학습 목표 글로 풀다가 e2·e3 를 빠뜨렸다. 재요청은 soft 위반 "5문장 → 4문장으로 줄이세요"가 맨 앞에 와서 문장만 줄이고 마커는 그대로였다(105자).
- 고침: `script_gen`에 선택 필드 `guide`(`preview` | `recap`)를 더하고 `script.md` 끝에 `guide:preview`, `guide:recap` 섹션을 새로 붙였다. 값이 있을 때만 system 끝(역할 섹션 뒤)에 붙고 `scenes.json`으로는 넘기지 않는다. 없으면 프롬프트는 바이트까지 그대로다(해시 30개 그대로). `outline_to_scenes`는 도입 항목이 섹션 제목이면 `preview`, 정리는 `recap`을 넣고, `outline_to_video` 대본 단계는 이전 1단계 결과에도 넣는다(1단계 재사용).
- 대비책: 대본 단계에서 도입·정리 장면이 마커 위반(`marker_set|order|duplicate|format`)으로 실패하면 그 장면만 항목 1개 `explain_lines`(도입 = 주제, 정리 = 강의 제목)로 바꿔 `1_scenes`를 고치고 대본 단계를 한 번 더 돈다(장면마다 한 번, 앞서 통과한 씬은 LLM 캐시). plan 은 `origin: "simplified"`, 경고 `script_simplified`, `video_result.json`의 `stages.script.simplified_scenes`. 본문 장면이거나 이미 단순화한 장면이 또 실패하면 중단한다.
- 숫자 비교: 번호 접미사(번, 호)가 붙은 숫자는 숫자만, 다른 숫자에 붙지 않은 자리에서 찾는다(`outline.has_word`). 진짜 실행에서 대본의 "7700번"이 조각의 "내선 7700(보안 데스크)"과 달라 지어낸 숫자 후보로 잡혔기 때문이다. "3번"과 "5번"처럼 숫자가 다르면 계속 잡고, 다른 단위("3분")는 한 글자까지 비교한다. 목차 점검(`grounding_check`), `check_outline_rules.py`, `check_video_rules.py`가 같은 함수를 쓴다.
- `check_video_rules.py`: 단계가 끝나지 않은 폴더면 "2_script/scenes.json 이 없음: 대본 단계가 끝나지 않았다"와 종료 코드 2.

#### 남은 과제

- **렌더러: 설명형 화면에 섹션 이름을 작게 표시.** 지금 설명형 5종은 `label`을 그리지 않아(구분 장면도 없으므로) 화면에서 섹션이 바뀐 것을 알 수 없다. 제목 위 작은 라벨(`SECTION n · 이름`)을 설명형에도 그리는 렌더러 작업이 필요하다. `explain_callout`의 강조 라벨(`badge`)과 자리가 겹치지 않게 하고, `renderer/src`가 바뀌므로 기준 프레임 해시 비교와 클립 캐시 무효화를 함께 확인한다.
- mock 은 핵심 내용 글을 그대로 화면 문장으로 쓰고 fanout·flow·table 을 고르지 않는다. 화면 다양성은 real 결과로 확인해야 한다.
- 근거 점검은 "글자가 있는지"만 본다 (11-8 한계와 같음). 뜻을 바꾼 문장은 사람이 봐야 한다.
- real 장면 구성은 가짜 응답으로만 시험했다(실호출 전). 출력 토큰 예상(장면당 약 420자)은 실측으로 보정한다.

### 11-10. 설명형 장면 → PPTX (`server/pipeline/scenes_to_pptx.py`, `server/media/pptx_icons.py`, 2026-10-24)

승인된 목차로 만든 설명형 장면(대본 포함)을 사람이 PowerPoint 에서 열어 고칠 수 있는 PPTX 로 내보낸다. 외부 호출 없음. 기존 경로 출력은 그대로다 (11-9 목록에 `outline_to_video` mock 끝까지(가짜 렌더)와 `deck_to_video --style explainer --dry-run` 을 더한 278개 파일, 고치기 전후 같음).

```bash
cd server
.venv/bin/python -m pipeline.scenes_to_pptx <outline_to_video --out 폴더 | 2_script 폴더 | scenes.json> --out <파일.pptx> [--font 이름]
.venv/bin/python -m pipeline.outline_to_video ... --pptx        # 대본 단계 뒤 <out>/deck.pptx, video_result.json 에 "pptx"
```

- 장면 하나 = 슬라이드 하나(16:9, 13.333x7.5in). 슬라이드 노트 = 그 장면의 대본에서 마커를 뺀 글(`cues.parse_markers().clean_text`, 발음 사전 적용 전). 설명형 5종만 받고, 계약(`check_explainer`)을 통과하지 못한 장면이 하나라도 있으면 아무것도 쓰지 않는다.
- 좌표는 렌더러(`renderer/src/explainer/*.tsx`, 1920x1080)와 같다: 1px = 6350 EMU = 0.5pt. 흰 배경, 포인트 색 하나(`theme` 의 primary, 기본 navy `#1E3A8A`), 경고만 빨강 `#C81E1E`.
- `--pptx` 를 주지 않으면 `outline_to_video` 의 코드 경로와 출력(`status.json` 단계 목록 포함)은 그대로다. PPTX 는 대본 단계 뒤 매번 다시 만들고(몇 초), 음성·렌더가 실패해도 남는다. 실패하면 오류 이름 `pptx_failed`.

| 템플릿 | 슬라이드 구성 (그림 없음, 모두 고칠 수 있는 개체) |
|---|---|
| 공통 | 제목 막대(포인트 색 도형) + 제목 글상자(맨 위 글: 다시 가져올 때 제목 자리) |
| lines | 문장마다 글상자 하나. 밑줄 핵심어(`marks`)는 굵게 + 포인트 색(경고 문장은 빨강). 아이콘이 있으면 아이콘이 글머리 자리, 없으면 글머리 문단 |
| fanout | 중심 상자(둥근 사각형, 글 포함) + 항목 글상자(글머리 문단) + 곡선 연결선(화살표 끝) |
| flow | 단계 상자(둥근 사각형, 글 포함, 위에 아이콘) + 직선 연결선. 경고 단계는 테두리·들어오는 화살표·아이콘이 빨강 |
| table | 진짜 표. 칸은 글자 ✓(포인트 색) / ✕(회색, 경고 행은 빨강) / 빈칸, 가로 구분선만 |
| callout | 테두리 상자 + 아이콘(info / triangle-alert) + 라벨 글상자 + 문장 글상자(글머리 문단) |

- **아이콘**: Lucide 경로(`renderer/src/icons/lucide.ts`, 271개)를 자유형 도형 경로(DrawingML `custGeom`)로 옮긴다. **아이콘 하나의 모든 경로 = 도형 하나**(색·크기를 PowerPoint 에서 바꿀 수 있음). 호·원·타원·둥근 사각형은 90도 이하 조각의 3차 베지어로 근사하고, `fill="currentColor"` 노드(점)만 채운다. 새 의존성 없음. 226개 모두 LibreOffice 로 그려 렌더러 시트(`tmp/c_check/frames/ex2_icons_sheet.png`)와 눈으로 비교했고 곡선이 깨진 것은 없었다(`tmp/c_check/frames/px_icons_1.png`, `px_icons_2.png`).
- **글꼴**: 기본 `맑은 고딕`(Windows 기본, Mac Office 동봉. 이름만 지정하므로 배포 라이선스 문제 없음), `--font` 로 바꾼다(예: `Pretendard`). `a:latin`, `a:ea` 둘 다 지정. python-pptx 는 글꼴을 파일에 넣지 못하므로 받는 사람 컴퓨터에 없으면 PowerPoint 가 대체한다.
- **글꼴 여유**: 렌더러 글자 크기 단계는 Pretendard(한글 0.864em, 계산 0.88em) 기준이다. PPTX 는 더 넓은 글꼴로 열릴 수 있어 한글 0.94em(나눔고딕 실측)으로 다시 세고, 줄 수 한도(렌더러와 같음)를 넘으면 2px 씩 줄인다(최소 28px). 글상자 폭은 안전 영역 오른쪽 끝(x 1760)까지 넓힌다. 둥근 사각형은 글 영역이 모서리 반지름 x 0.293 만큼 안쪽이라 여백에서 그만큼 뺀다. 줄인 곳 수는 결과의 `shrunk`, 줄여도 넘칠 수 있는 곳은 `unfit`(지금까지 0).
- **결정성**: `core.xml` 시각을 고정해 같은 입력이면 zip 안 모든 파일이 같다(zip 항목 시각만 다를 수 있다).

#### 확인 (2026-10-24, LibreOffice 로 PDF -> PNG, 확인용 대체 글꼴 나눔고딕)

- 이 서버에는 맑은 고딕이 없어 확인용 fontconfig 에서 `맑은 고딕` -> 나눔고딕(한글 0.94em, 계산 기준보다 넓음)으로 바꿔 그렸다. 낱말 위치(`pdftotext -bbox`)를 각 글상자·도형·표 칸과 비교했다. 세로 1.7px 은 고정 줄 높이보다 글꼴 ascent+descent 가 조금 큰 만큼이다(줄이 하나 더 생기면 40px 이상).

| 덱 | 슬라이드 | 낱말 | 가로로 상자 밖 | 세로로 4px 넘게 밖 | 안전 영역 밖 | 글자 줄임 |
|---|---|---|---|---|---|---|
| `tmp/otv_real` 장면 | 14 | 242 | 0 | 0 (최대 1.7px) | 0 | 1곳 |
| 한도 끝까지 채운 시험 장면(템플릿마다 계약 한도 끝, 13장) | 13 | 320 | 0 | 0 (최대 1.7px) | 0 | 16곳 |

- 그림: `tmp/c_check/frames/px_contact_sheet.png`(14장), `px_stress_contact_sheet.png`(13장), 각 장 `px_NN.png`. LibreOffice 는 한글과 숫자·영문 사이에 간격을 자동으로 넣어("12 자", "기기 ,") 실제보다 조금 넓게 그린다(PowerPoint 에는 이 동작이 없다).

#### 다시 올리기 (`import_` -> `slides_to_scenes --style explainer`, mock)

- 제목은 모두 맨 위 글로 읽히고, 노트는 모두 대본 근거 글(`source_text`)로 들어간다. 다시 읽은 제목·화면 글·노트는 원래 장면과 모두 같다(`pptx_parse`).
- 글 없는 도형(빈 도형) 수는 아이콘 하나를 도형 하나로 만들어 슬라이드당 최대 9개(아이콘 4개 fanout = 막대 1 + 아이콘 4 + 연결선 4)이고, 건너뛰기 기준 10개에 닿지 않는다(`complex_shapes` 0건).
- `tmp/otv_real` 14장 -> 씬 13개: lines 5장은 lines, callout 5장은 lines(문장 = 항목, 라벨은 근거 글), fanout(도입) -> flow, flow 2장 -> fanout(상자 3개가 열 배치로 읽힘), lines 1장 -> fanout, 표 1장은 건너뜀.

#### 한계

- **표 슬라이드는 다시 올리면 건너뛴다** (`slides_to_scenes`의 `table_slide`). 표는 진짜 표로 내보내는 것이 사람이 고치기 좋아서 그대로 두었다. 다시 올렸을 때 표를 `explain_table`로 읽는 것은 PPT 분석 개선(⑤ 영역, `slide_image` 과제)과 함께 `slides_to_scenes`에서 한다.
- 2단계 flow 는 다시 올리면 두 상자가 한 줄(행 배치)로 읽혀 둘째 단계가 항목에서 빠진다(노트에는 남음). 3~4단계는 열 배치로 읽혀 fanout 이 된다. 연결선은 순서 신호로 읽지 않는다.
- 줄 수는 글자 폭 추정으로 센다(글꼴 실측 아님). 맑은 고딕 실측은 맑은 고딕이 있는 컴퓨터에서 PowerPoint 로 열어 확인해야 한다.
- 화면에서 차례로 나타나기(큐), 밑줄 애니메이션, 장면 전환은 PPTX 에 넣지 않는다.

---

## 13. 비용 관리

- 외부 호출 `JOB.cost_usd` 기록 → 버전·강의 합계 (P4)
- 기본은 Mock(`PROVIDER_MODE=mock`). 실제 호출은 CLI의 `--llm real`·`--tts real`, 또는 웹의 진짜 실행(`WEB_ALLOW_REAL` + `WEB_ADMIN_TOKEN`, 11-6)일 때만 열린다. `ENV`는 Mock·실제와 무관하다(`ENV=prod`는 로그인 필수 검사에만 쓰인다, 11-6 "로그인")
- TTS 캐시 키 `sha256(normalized_text + voice_id + settings)` — 큐 마커 위치만 바뀌면 TTS 재호출 없이 cue만 재계산
- 비전 분석은 슬라이드당 1회, 결과 캐시
