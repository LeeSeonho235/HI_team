# Handoff.md — 작업 인수인계 / 현재 상태

> v0.6 · 2026-10-19. 세션이 끝날 때마다 **"현재 상태"와 "다음 할 일"을 갱신**한다.
> 이 파일은 팀 전원이 건드려서 충돌이 가장 많이 난다. 고치기 전에 `git pull`, 고친 뒤엔 바로 올린다.

---

## 현재 상태 (2026-10-19)

**PPTX 한 개 → 슬라이드 분석 → Claude 대본 → ElevenLabs 음성 → 말하는 순간 항목이 강조되는 강의 영상**의 각 단계가 동작한다. 단계를 한 줄로 잇는 명령(`deck_to_video`)과 웹 연결은 아직 없다.

- 테스트: pytest **729개** 통과 (`cd server && .venv/bin/pytest -q`). 테스트는 실제 API를 부르지 않는다.
- 진짜 부품으로 끝까지 돈 것: Claude 대본 3씬 → 진짜 음성 → 강의 1개(84초, 경고 0). 이후 템플릿 5종과 그림 슬라이드 처리는 **mock으로만** 끝까지 확인했다.
- **웹 시제품은 있지만 파이프라인과 연결돼 있지 않다.** 루트의 React + Vite 시제품(`src/`, `index.html`, `vite.config.js`, 이름 `edu-video-skeleton`, 제목 "교육영상 생성", 포트 3007 고정)이다. `server/api/main.py`는 라우트가 없는 빈 앱이라 업로드·실행·재생이 안 된다.
- **서버 설치 완료**: LibreOffice 24.2.7.2, poppler-utils, 한글 폰트(나눔, Noto CJK). `bad_deck.pptx`를 PDF → PNG로 바꿔 한글이 깨지지 않는 것을 확인했다. 아직 파이프라인에는 쓰지 않는다.

### 만들어진 것

| 단계 | 파일 | 한 줄 설명 |
|------|------|-----------|
| 서버 뼈대 | `server/core/`, `server/api/main.py` | DB 모델 7개, 설정. API 라우트 없음 |
| Provider | `server/providers/` | LLM·TTS 인터페이스 + Mock + 실제(Claude, ElevenLabs) |
| PPTX 가져오기 | `server/media/pptx_parse.py`, `pipeline/import_.py` | 글자·표·그림(파일로 저장)·노트·글자 크기를 `slides.json`으로 |
| 슬라이드 → 씬 | `pipeline/slides_to_scenes.py` | 규칙 기반. 항목 1~4개, 그림이 있으면 `image_focus`, LLM은 후보 **번호만** 고름 |
| 대본 생성 | `pipeline/script_gen.py`, `prompts/script.md` | 항목 수만큼 마커 `{{e1}}..{{eN}}` 포함 대본. 문장 수 + 문장당 글자 범위로 분량 지시 |
| 템플릿 계약 | `server/media/templates.py` | 템플릿별 항목 수 범위, 그림 허용 여부. `RENDERABLE = TEMPLATES` |
| 그림 처리 | `server/media/images.py` | 경로·형식·크기 검증, 단계마다 자기 media 폴더로 복사 |
| 큐 계산 | `server/media/cues.py` | 마커 위치 × 음성 글자별 시각 = 강조 시각 |
| 씬 렌더 | `pipeline/scene.py`, `renderer/` | Remotion. 템플릿 5종 + 팔레트(theme) 구조 + 마지막 8프레임 페이드 아웃 |
| 강의 조립 | `pipeline/lecture.py` | 섹션 우선 묶기, 상한 4분, 씬 중간에서 안 자름, 렌더 캐시 |

**렌더러 템플릿 5종**: `title_bullets`(제목+글머리), `image_focus`(그림 + 캡션 0~3개, 가로로 긴 그림은 캡션을 아래로), `steps`(번호 카드와 화살표), `cards`(2~4개), `section_title`(어두운 배경, 마커 0개). 샘플은 `samples/templates_example.json`(8씬).

### 실행 방법 (저장소 루트에서, 기본은 전부 mock = 무료)

```bash
P=server/.venv/bin/python
$P -m pipeline.import_ samples/bad_deck.pptx --out tmp/import
$P -m pipeline.slides_to_scenes tmp/import/slides.json --out tmp/scenes_in --llm mock
$P -m pipeline.script_gen tmp/scenes_in/scenes_input.json --out tmp/script --llm mock
$P -m pipeline.lecture tmp/script/scenes.json --out tmp/lecture
```

- 템플릿 8종 샘플: `pnpm make-images ../samples/media`(renderer 폴더에서, 처음 한 번) 후 `$P -m pipeline.lecture samples/templates_example.json --out tmp/lecture_templates`
- 진짜 대본: `script_gen ... --llm real --max-scenes N` (Claude API 비용). 길이 위반만 남은 씬을 멈추지 않고 경고로 통과시키려면 `--allow-length-warning`(기본 끔).
- 진짜 음성: `lecture ... --tts real --voice JBFqnCBsd6RMkjVDRZzb` (ElevenLabs 크레딧).
- 같은 입력은 캐시를 써서 두 번째부터 비용이 들지 않는다. 캐시만 쓰는 검증은 `script_gen --replay`(호출이 구조적으로 불가능).
- `--tts real`은 `--voice`가 필수. 샘플의 `voice_id: mock`으로는 호출 전에 막힌다.
- 웹 시제품: 처음 한 번 `npm install`, 그다음 `npm run dev`. 포트 3007은 **한 명만** 쓸 수 있으니 다른 사람은 `npm run dev -- --port 3008`. VS Code 아래 **Ports** 탭에서 그 포트를 전달한 뒤 `http://localhost:포트`로 연다.
- PPT → 이미지 시험: `soffice -env:UserInstallation=file:///tmp/lo_profile_$USER --headless --convert-to pdf --outdir <폴더> <파일.pptx>` 후 `pdftoppm -png -scale-to-x 1920 -scale-to-y 1080 <pdf> <접두어>` (`-r 144`는 폭이 1921이 되므로 쓰지 않는다).

## 비용과 키 규칙

| 항목 | 상태 |
|------|------|
| ElevenLabs | 무료 플랜 월 10,000크레딧, 1글자 = 1크레딧. 남은 약 8,850 (10/17 기준, 이후 실호출 없음) |
| Claude API | 선불 5달러 충전, 사용 약 $0.02 미만. 기본 모델 `claude-haiku-5-5` (Opus·Fable·미등록 모델은 코드가 막음) |
| 글자당 음성 시간 | 진짜 음성 약 0.135초, mock 0.18초 (4분 ≈ 1,700자) |

1. **키는 서버 루트 `.env`에만 둔다.** 터미널 `read -rs`로 입력하고, 채팅·메모장·스크린샷·Claude Code 대화에 붙이지 않는다.
2. **키 관리자는 한 명.** 실제 호출(`--llm real`, `--tts real`)은 그 사람이 한다. 팀원은 mock으로 개발한다.
3. 키가 화면이나 채팅에 한 번이라도 노출되면 **폐기하고 새로 발급**한다 (10/17에 한 번 있었고 폐기·재발급함).
4. 진짜 호출 전에 씬 1개로 먼저 시험하고 Console 잔액과 크레딧을 확인한다. 자동 충전은 끈다.
5. 개발·테스트는 mock, 진짜 호출은 확인용과 최종 영상에만.
6. **저작권 자료(교재 PPT 등)는 저장소에 올리지 않는다.** 로컬 시험용은 `.git/info/exclude`로 제외하고, 외부 API(`--llm real`, `--tts real`)로 보내지 않는다. 데모와 블라인드 테스트는 팀이 직접 만든 PPT로 한다.

## 막힌 것 / 확인 필요

| 항목 | 상태 | 영향 |
|------|------|------|
| 웹 방향 | 기존 React + Vite 시제품을 이어 쓰는 것을 제안 (문서의 Next.js 계획은 폐기 후보) | 팀 확인 필요. Architecture.md의 Next.js 문구 정리 필요 |
| 평가 방식 | 시연 영상인지 동작하는 웹인지 미확인 (멘토 OT 답변 확인 필요) | D와 웹 연결의 순서가 달라짐 |
| 서버 외부 접속 | 미확인 | 링크로 보여 주려면 배포 또는 포트 개방 필요 |
| Remotion 라이선스 | 학생 팀 범주·가격 미확인 | 직원 4명 이상 영리 기업이 쓰면 유료일 수 있음 → 기업에 고지 |
| 기업 답변 | 아바타 없이 괜찮은지, Udemy 계정, 부분 수정 단위 | |
| 실제 PPT 시험 | 샘플은 AI가 만든 것, 교재 PPT는 로컬 확인만 | 건너뛰기 기준·그림 자격 기준(짧은 변 120px, 면적 8%)은 샘플에 맞춘 약한 값 |
| ElevenLabs 상업 이용 | 무료 플랜 조건 미확인 | Udemy 업로드 전 요금제 확인 |

### 알려진 한계

- **코드가 못 잡는 것**: 대본의 새 사실 추가 여부, 마커가 키워드를 처음 말하는 구절 앞인지, 그림 속 내용(대본 생성은 그림을 보지 못한다) → 사람이 검토해야 한다.
- **intro 대본 길이가 경계에서 불안정**: 실호출 관측 intro 7회 중 약 3회만 한 번에 통과(재요청 안내가 문장 수와 글자 수를 모순되게 말하는 것이 원인으로 분석됨). `--allow-length-warning`으로 멈춤은 막았고, 프롬프트 재설계(PR 2 계획)는 보류 중. 경고로 통과한 씬은 사람이 읽어서 확인한다.
- **섹션 = 슬라이드 제목**: 제목이 글자까지 같아야 같은 섹션이라, 띄어쓰기만 다른 제목("인수와 매개변수" 대 "인수와 매개 변수")이 다른 강의로 갈라진다.
- **팔레트 1개**: 색은 아직 모두 버건디 계열. 아이콘 자리는 의미 없는 기하 도형.
- 어두운 씬과 흰 씬 사이는 페이드 없이 컷 (이어붙이기가 `-c copy`이고 xfade가 Remotion의 FFmpeg에 없다).
- 어두운 배경의 글자 대비는 눈으로만 확인했다. 4개짜리 steps에서 15자 키워드는 카드 안에서 단어 중간에 줄바꿈될 수 있다.
- emf/wmf 그림은 지원하지 않는다(그림 없는 슬라이드로 취급). 코드 슬라이드는 임시 휴리스틱으로 건너뛰며 실제 코드 슬라이드로는 검증하지 못했다.
- 모델이 단어 사이 공백을 빠뜨리는 경우가 있다 → 자막 단계에서 `clean_text` 공백 정리 필요.
- 문단형 슬라이드의 키워드는 규칙만으로는 문장 조각이 된다. LLM 번호 고르기는 가짜 provider로만 시험했다.

### 렌더러 FFmpeg 제약 (Remotion에 들어 있는 축소 빌드)

- 없는 것: `subtitles`, `drawtext`, `overlay`, `xfade`, `fade` 필터 → **자막은 Remotion 화면 위에 글자로 얹어야 하고**, 씬 사이 크로스 디졸브는 못 한다.
- 있는 것: `amix`, `volume`, `loudnorm`, `adelay`, `apad`, `atempo` 등 → 배경음악 섞기와 음량 맞추기는 가능(오디오 재인코딩이 필요해 `-c copy`와 따로 정해야 한다).
- 서버에 FFmpeg가 따로 없어 `npx remotion ffmpeg`, `npx remotion ffprobe`를 쓴다. 작업 전에 `npx remotion ffmpeg -filters`로 실제 필터를 확인한다.

## 다음 할 일

**코드**
1. [ ] **D**: 템플릿 선택 규칙(어느 슬라이드가 어느 템플릿), 같은 템플릿 3번 연속 방지, 섹션마다 팔레트, `title_only`·표지를 `section_title`로, 제목 띄어쓰기 정규화
2. [ ] **PPT → 이미지 변환 + `slide_image` 템플릿**: 건너뛰던 슬라이드(복잡한 도형, 표)를 원본 모양 그대로 사용. 큐 대상이 영역이 되는 문제와 4:3 슬라이드 레터박스 확인 필요
3. [ ] `deck_to_video`: PPTX 하나 → 강의 영상을 한 줄로 (단계 사이 비용 요약과 확인)
4. [ ] 웹 연결: API 라우트(업로드, 실행, 상태, 영상 받기) + 시제품 연결. 웹의 `생성`은 기본이 mock, 진짜 호출은 서버 설정에서 키 관리자가 켠 경우에만
5. [ ] 부분 수정, 자르기 (씬 경계 시각은 `lectures.json`에 이미 있음)
6. [ ] 자막(공백 정리 포함), 배경음악, 점검 보고서, `table`·`code` 템플릿
7. [ ] 프롬프트 재설계(PR 2): 재요청 안내를 "정확히 N문장, 문장당 c자, 최대 L자"로 통일, 1차 문장 길이 편향 보정
8. [ ] 팀 분업이 정해지면 `renderer/`(템플릿 디자인, 의미 있는 아이콘, Canva 자산)를 팀원에게

**코드 외**
9. [ ] 기업에 후속 질문: 아바타 없이 괜찮은지, Udemy 계정, 부분 수정 단위, Remotion 라이선스 고지
10. [ ] 블라인드 테스트용 실제 PPT 2개(저작권 문제 없는 것), Udemy 요건 조사
11. [ ] ElevenLabs 요금제(상업 이용·월 한도) 확인
12. [ ] 멘토 답변 정리: 평가 방식, 서버 외부 접속, 서버 자원 제한

## 결정된 사항

| 날짜 | 결정 | 이유 |
|------|------|------|
| 10/17 | 씬 단위 파이프라인, 씬 → 강의(≤4분), 4분은 상한이지 목표가 아님 | 부분 수정·분할 요구, 억지로 늘리지 않음 |
| 10/17 | 섹션을 쪼개지 않는 강의 묶기 | 챕터 단위로 끊겨야 이어 보기 쉬움 |
| 10/17 | 분량은 글자 수가 아니라 **문장 수**로 지시 | 모델이 글자 수를 못 셈 (목표 80/160/230 → 206/239/351자) |
| 10/17 | LLM은 문장을 쓰지 않고 후보 **번호만** 고름 (슬라이드 → 씬) | 원문에 없는 말이 섞일 수 없게 |
| 10/17 | 잘림·400은 재호출하지 않고 중단 | 비용 보호 |
| 10/17 | thinking: Haiku `disabled`, Sonnet `between_tools`, 끌 수 없는 모델은 호출 금지 | 대본 생성은 추론 불필요 |
| 10/17 | 렌더 검증은 프레임 PNG sha256 비교 (편집 전에 기준 저장) | mp4 바이트는 매번 다름 |
| 10/17 | 서버 `uv` 없음 → venv + pip, ffprobe는 `npx remotion ffprobe` | 설치 권한 없음 |
| 10/17 | 아바타 제외(추후), 생성형 영상 모델은 핵심에서 제외 | 범위·결과 일관성 |
| 10/18 | 씬 데이터는 1~4개 항목, 템플릿별 제약 표(`templates.py`) | "정확히 3개"가 중복·버림의 원인이었음 |
| 10/18 | 그림 슬라이드는 건너뛰지 않고 `image_focus`, 그림은 단계마다 자기 media로 복사하고 JSON에는 상대경로만 | 원본 보존, 경로 이탈 방지 |
| 10/18 | `--allow-length-warning`(기본 끔): 분량·문장 50자 위반만 경고로 통과, 마커 위반은 중단 | 한 씬 실패로 덱 전체가 멈추는 것을 방지 |
| 10/19 | 템플릿 5종 + theme(색은 Context에서 읽음, 서버는 ID만 넘김), 씬 전환은 씬 안 페이드 아웃 | 이어붙이기 `-c copy` 유지, xfade 없음 |
| 10/19 | 웹은 기존 React + Vite 시제품을 이어 쓰는 것을 제안 | 이미 있고 Remotion Player와 맞음 (팀 확인 필요) |

## 팀 협업 규칙

1. **브랜치**: `feature/이름-내용` (영어 소문자, 하이픈). 한 브랜치 = 한 가지 작업, PR로 main에 합치고 `git branch -d`.
2. **작업 시작 전 `git pull`.** 팀원 컴퓨터는 자동으로 안 바뀐다. 안 보이면 `git branch`로 main인지 확인.
3. main 최신을 내 브랜치로: `git fetch origin` 후 `git merge origin/main` (`origin/`을 빼면 옛 main과 합쳐 "Already up to date").
4. **force push 금지.**
5. **commit 전에 `git status`로 올라갈 파일 확인.** `.env`, `.venv`, `node_modules`, `tmp/`, `samples/media/`, 교재 PPT, `*.egg-info`가 있으면 안 됨. `git add .` 대신 경로 지정.
6. pull 인증 오류: VS Code `Developer: Reload Window` 또는 터미널 `Relaunch Terminal`. `git diff`가 `(END)`에서 멈추면 `q`를 누르거나 `git config --global core.pager cat`.
7. **Claude Code에 시킬 때**: 한 요청에 한 덩어리, 완료 기준과 함께. "계획부터 보여줘". 끝나면 `pytest`, `git status`, `git diff --stat`로 직접 확인. 바뀌면 안 되는 테스트(골든 등)가 깨지면 고치지 말고 멈춰서 보고하게 한다. 실제 호출(`--llm real`, `--tts real`)은 사람이 직접 실행.
8. 렌더러를 고칠 때는 **편집 전에 기준 프레임 해시를 먼저 저장**하고, 기존 템플릿의 해시가 그대로인지 확인한다.
9. Handoff.md는 한 번에 한 사람이 고친다.

## 팀 역할 (채워 넣기)

| 이름 | 전공 | 담당 |
|------|------|------|
|  |  | PM · 문서 · 기업 커뮤니케이션 · Udemy |
|  |  | 백엔드 API · 작업 큐 |
|  |  | PPT 분석 · 프롬프트 · 품질 |
|  |  | Remotion 템플릿 · 자막 |
|  |  | 웹 화면 |
| 임채진 | 정보통신 |  |

---

## 작업 로그

### 2026-10-19
- 템플릿 5종(`steps`, `cards`, `section_title` 추가)과 theme 구조, 씬 전환 페이드 아웃
- 서버 설치 확인: LibreOffice·poppler·한글 폰트, PPT → PNG 변환 품질 확인(`bad_deck`)
- `samples/templates_example.json` 추가, 문서 갱신(Handoff v0.6)

### 2026-10-18
- 씬 계약을 1~4개 항목으로 일반화(`templates.py`), 그림 슬라이드를 `image_focus` 씬으로, `Scene` 컴포지션과 `image_focus` 레이아웃
- `script_gen --allow-length-warning`, `--replay`, `--debug-save-raw`, 문장 수 기반 분량 지시

### 2026-10-17 (하루 요약)
- 서버 뼈대, PPTX 가져오기, Remotion 렌더러, 강조 큐(렌더·계산), 씬 파이프라인
- ElevenLabs 연결, `--tts real --voice`, 강의 조립
- Claude API 연결, 대본 생성기, 슬라이드 → 씬 변환
- 문서 v0.1 ~ v0.5, 샘플 PPT 2개(good/bad), 협업 규칙 정리
