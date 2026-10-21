# Handoff.md — 작업 인수인계 / 현재 상태

> v0.7 · 2026-10-21. 세션이 끝날 때마다 **"현재 상태"와 "다음 할 일"을 갱신**한다.
> 이 파일은 팀 전원이 건드려서 충돌이 가장 많이 난다. **조장만 수정**하고, 고치기 전에 `git pull`, 고친 뒤엔 바로 올린다.

---

## 현재 상태 (2026-10-21)

**PPTX 한 개 → 강의 영상**이 한 줄 명령과 웹 화면 양쪽으로 끝까지 동작한다. 웹에서는 mock(무음, 템플릿 대본)만 돌고, 진짜 음성 결과는 CLI로 만든 폴더를 "예시 결과"로 등록해서 보여 준다.

- 테스트: pytest **1083개** 통과, 1개 skip (`cd server && .venv/bin/pytest -q`). 테스트는 실제 API를 부르지 않는다.
- 진짜 부품으로 끝까지 돈 것: `good_deck`을 Claude 대본 + ElevenLabs 음성으로 1회 (7씬, 강의 1개 193.6초, 길이 경고로 통과한 씬 2개). 이 결과가 웹 "예시 결과"로 등록돼 있다.
- 샘플 덱 2개(`good_deck`, `bad_deck`)와 교재 일부(로컬 전용, 저장소에 없음)로만 확인했다. **팀이 직접 만든 실제 덱으로는 아직 돌려 보지 않았다.**
- 서버 설치 완료: LibreOffice 24.2, poppler, 한글 폰트. 슬라이드 → PNG 변환 품질은 확인했지만 **파이프라인에는 아직 쓰지 않는다.**

### 만들어진 것

| 영역 | 파일 | 한 줄 설명 |
|------|------|-----------|
| PPTX 가져오기 | `server/media/pptx_parse.py`, `pipeline/import_.py` | 글, 표, 그림(파일 저장), 노트, 글자 크기, 글머리 종류를 `slides.json`으로 |
| 슬라이드 → 씬 | `pipeline/slides_to_scenes.py` | 규칙 기반(LLM은 후보 번호만). 템플릿 선택, 연속 방지, 섹션 정규화, 표지와 구분 슬라이드 처리, 섹션별 팔레트 배정 |
| 템플릿 계약 | `server/media/templates.py` | 템플릿별 항목 수, 화면 글 길이 한도, 그림 허용, 팔레트 ID 목록 |
| 대본 생성 | `pipeline/script_gen.py`, `prompts/script.md` | Claude 대본. 문장 수 + 문장당 글자 범위로 분량 지시, 마커 `{{e1}}..{{eN}}` |
| 그림 처리 | `server/media/images.py` | 경로, 형식, 크기 검증, 단계마다 자기 media 폴더로 복사 |
| 큐 계산 | `server/media/cues.py` | 마커 위치 × 음성 글자별 시각 = 강조 시각 |
| 씬 렌더 | `pipeline/scene.py`, `renderer/` | Remotion. 템플릿 8종, 팔레트 4종, 마지막 8프레임 페이드 아웃 |
| 강의 조립 | `pipeline/lecture.py` | 섹션 우선 묶기, 상한 4분, 렌더 캐시 |
| **한 줄 실행** | `pipeline/deck_to_video.py` | 위 단계를 이어서 실행. `status.json`, `deck_result.json`, 안전장치, `--dry-run` |
| **웹 API** | `server/api/` | 업로드, 실행, 상태, 영상 받기. 항상 mock, 동시 실행 1개 |
| **웹 화면** | `src/` (React + Vite) | 업로드, 진행, 결과 재생, 예시 결과, 최근 작업 |

**템플릿 8종**: `title_bullets`(Scene 쪽은 `TitleBulletsV2.tsx`), `image_focus`, `steps`, `cards`, `section_title`, `big_statement`, `definition`, `checklist`.
**팔레트 4종**: burgundy, teal, navy, orange. 섹션 번호 n으로 `(n-1) % 4`, 표지는 burgundy, 구분 슬라이드는 다음 섹션의 색.
**템플릿 선택 우선순위**: image > steps(번호, 화살표, 제목 키워드) > checklist(요약 제목) > definition(`용어: 정의` 한 쌍) > big_statement(마침표로 끝나는 40자 이하 한 문장) > cards > title_bullets. 새 템플릿은 원문이 한도 이하일 때만 고르고 줄이지 않는다.

### 실행 방법 (저장소 루트에서, 기본은 전부 mock = 무료)

```bash
P=server/.venv/bin/python
# PPTX 하나를 영상으로 (한 줄)
$P -m pipeline.deck_to_video samples/good_deck.pptx --out tmp/dtv_good --dry-run   # 계획만 보기, 외부 호출 0회
$P -m pipeline.deck_to_video samples/good_deck.pptx --out tmp/dtv_good             # mock으로 끝까지
# 진짜 호출 (키 관리자만): 실행 전에 예상 호출을 보여 주고 확인을 받는다
$P -m pipeline.deck_to_video <pptx> --out <폴더> --llm real --tts real --voice JBFqnCBsd6RMkjVDRZzb --allow-length-warning
```

- 결과: `<out>/4_lecture/lecture_N.mp4`, `<out>/deck_result.json`(본문 없음), `<out>/status.json`(단계 상태, 웹이 폴링).
- 같은 `--out`으로 다시 실행하면 완료된 단계를 재사용한다. 입력 PPT가 바뀌면 거절하므로 새 폴더를 쓴다.
- 안전: `--tts real`은 `--voice` 필수, `--yes` 없이 비대화형이면 종료(코드 2), 상한 씬 12개와 real TTS 2,500자.
- **웹 화면 보기**: 터미널 1 `cd server && .venv/bin/python -m api.serve`(8000), 터미널 2 `npm run dev`(3007, 처음 한 번 `npm install`). VS Code **Ports** 탭에서 3007만 Forward(Private). **Public으로 바꾸지 않는다**(인증 없는 서버).
- 진짜 음성 결과를 웹 "예시 결과"로 등록: `server/.venv/bin/python -m api.register_result "$PWD/tmp/real_good" --name "표시 이름"` (서버에서만, 웹 라우트 없음).
- 오래된 작업 정리: `python -m api.cleanup`(기본은 목록만, `--apply`를 붙여야 삭제, 예시는 제외).
- 팀원은 다른 포트: `npm run dev -- --port 3008`.
- PPT → 이미지 시험: `soffice -env:UserInstallation=file:///tmp/lo_profile_$USER --headless --convert-to pdf --outdir <폴더> <pptx>` 후 `pdftoppm -png -scale-to-x 1920 -scale-to-y 1080 <pdf> <접두어>`.

## 비용과 키 규칙

| 항목 | 상태 |
|------|------|
| ElevenLabs | 무료 플랜 월 10,000크레딧, 1글자 = 1크레딧. 10/21 `good_deck` 1회(약 1,400자) 사용. 남은 양은 ElevenLabs 화면에서 확인 (추정 약 7,400자). 같은 입력은 캐시를 써서 다시 만들어도 크레딧이 들지 않는다 |
| Claude API | 선불 5달러, 누적 사용 약 $0.05 미만(추정). 기본 모델 `claude-haiku-5-5` |
| 진짜 음성 글자당 시간 | 약 0.135초 (mock 0.18초) |

1. **키는 서버 루트 `.env`에만 둔다.** 채팅, 메모장, 스크린샷, Claude Code 대화에 붙이지 않는다.
2. **키 관리자는 한 명.** `--llm real`, `--tts real`은 그 사람이 직접 실행한다. 팀원은 mock으로 개발한다. 웹 API는 키를 받지 않고 항상 mock으로만 돈다(환경변수에 키가 있어도).
3. 키가 화면이나 채팅에 노출되면 **폐기하고 새로 발급**한다.
4. 진짜 호출 전에 `--dry-run`으로 예상 호출을 보고, 씬 1개로 먼저 시험한다. 자동 충전은 끈다.
5. **저작권 자료(교재 PPT 등)는 저장소에 올리지 않고 외부 API(`--llm real`, `--tts real`)로 보내지 않는다.** 로컬 시험용은 `.git/info/exclude`로 제외한다. 데모는 팀이 직접 만든 PPT로 한다.
6. 저장소에 올리지 않는 것: `.env`, `tmp/`, `samples/media/`, `server/uv.lock`(누가 만들었는지 미확인, 팀은 pip를 쓰기로 함), 교재 PPT.

## 막힌 것 / 확인 필요

| 항목 | 상태 | 영향 |
|------|------|------|
| 평가 방식, 서버 외부 접속 | 미확인 (OT에서 물어보지 않음, 때가 되면 조장이 알려 줌) | 웹 시연 방법 |
| **실제 덱 시험** | 팀이 직접 만든 덱 필요 (그림 위 글, PPT 도형 다이어그램, 번호 목록, 정의, 요약, 구분 슬라이드를 섞어서) | 선택 규칙 정확도, `slide_image` 필요 여부 판단 |
| Remotion 라이선스 | 학생 팀 범주와 가격 미확인 | 영리 목적 사용 시 유료일 수 있음 → 기업에 고지 |
| ElevenLabs 상업 이용 | 무료 플랜 조건 미확인 | Udemy 업로드 전 확인 |
| 기업 답변 | 아바타 없이 괜찮은지, Udemy 계정, 부분 수정 단위 | |
| 팀 역할 | 아래 표 비어 있음 | 4단계 분담 |

### 알려진 한계

- **그림 속 내용**: 대본 생성은 그림을 보지 못하고 슬라이드 글과 노트 범위에서만 말한다. 그림 안에 글이 없으면(우리 도형 샘플) 화면만으로는 뜻을 알기 어렵다.
- **PPT 도형으로 그린 다이어그램은 건너뛴다**(`complex_shapes`, 도형 10개 이상). 표 슬라이드도 건너뛴다(`table_slide`). `slide_image`나 `table` 템플릿이 필요한 곳.
- **대본 길이가 경계에서 흔들린다**: 진짜 호출에서 7씬 중 첫 시도 통과 2씬(나머지는 재요청). `--allow-length-warning`으로 멈춤은 막았고 경고 통과 씬은 사람이 읽어서 확인한다. 프롬프트 재설계(PR 2 계획: 재요청 안내 통일, 1차 문장 길이 편향 보정)는 보류.
- 모델이 문장 사이 공백을 빠뜨리는 경우가 있다 → 자막 단계에서 `clean_text` 공백 정리 필요.
- 마커 위치(키워드를 처음 말하는 구절 앞인지)와 새 사실 추가 여부는 코드가 못 잡는다. 마커 직후 조사는 soft 경고(`marker_followed_by_particle`)로만 잡는다.
- 흰 배경 템플릿은 팔레트가 바뀌어도 포인트 색만 바뀐다(체감 변화는 어두운 화면과 `big_statement`가 큼). 강조색과 제목색이 같다. 아이콘 자리는 의미 없는 기하 도형.
- 어두운 씬과 흰 씬 사이는 페이드 없이 컷(이어붙이기 `-c copy`, Remotion FFmpeg에 xfade 없음).
- `title_bullets` 코드가 두 벌: `TitleBullets.tsx`(레거시 컴포지션, 수정 금지), 이후 수정은 `TitleBulletsV2.tsx`.
- `cards`, `steps` 카드 안 글자가 위쪽에 붙어 있다(정렬 보완은 미룸).
- 웹: 속도 제한과 동시 실행 슬롯이 메모리 기준(workers=1), 렌더 시간 제한 없음, "다시 시도"는 같은 파일을 다시 올리는 방식, 섹션 이름(슬라이드 제목)이 응답에 포함됨(인증 없는 데모 서버 전제).
- `lectures.json`(기존 `run_lecture` 산출물)에는 입력 경로가 절대경로로 남는다. 외부에 그대로 공유하지 않는다.
- emf/wmf 그림은 지원하지 않는다. 코드 슬라이드는 임시 휴리스틱으로 건너뛰며 실제 코드 덱으로 검증하지 못했다.

### 렌더러 FFmpeg 제약 (Remotion 내장 빌드)

- 없는 것: `subtitles`, `drawtext`, `overlay`, `xfade`, `fade` → **자막은 Remotion 화면 위에 글자로 얹어야** 하고 씬 사이 크로스 디졸브는 못 한다.
- 있는 것: `amix`, `volume`, `loudnorm`, `adelay`, `apad` 등 → 배경음악 섞기와 음량 맞추기는 가능(오디오 재인코딩 필요).
- 서버에 FFmpeg가 따로 없어 `npx remotion ffmpeg`, `npx remotion ffprobe`를 쓴다.

## 다음 할 일

**데모까지 (조장 혼자)**
1. [ ] **직접 만든 덱으로 전체 실행**: 웹에 올려 mock으로 돌리고, 필요하면 CLI로 진짜 음성 1회. 그림 위 글, 다이어그램 건너뜀, 선택 규칙, 대본 어색한 곳을 확인
2. [ ] 그 결과에 따라 보완: `slide_image`(슬라이드를 이미지로 쓰는 템플릿) 또는 `image_focus labels`(그림 위 라벨), 대본 프롬프트 손보기
3. [ ] 데모용 "예시 결과"를 직접 만든 덱의 진짜 음성 영상으로 교체
4. [ ] Handoff 갱신과 팀원용 작업 카드

**4단계 (데모 이후, 팀원과 분담)**
5. [ ] 웹 화면 꾸미기(화면 단위: `UploadPanel`, `ProgressPanel`, `ResultPanel`, `ExamplesPanel`, `RecentJobs`, 스타일은 `src/styles.css`의 `:root` 변수에만). 기존 시제품에서 제거한 가짜 화면(대본 편집, 자가진단, 미리보기)은 **실제 기능으로 만들 후보**
6. [ ] 자막(공백 정리 포함), 점검 보고서, 부분 수정과 자르기, 배경음악
7. [ ] 표 슬라이드(`table`, `comparison`), 의미 있는 아이콘, `code` 템플릿
8. [ ] 웹에서 진짜 호출을 켜는 2단계 승인(dry-run 결과 표시 후 승인) 설계
9. [ ] 프롬프트 재설계(PR 2), 보조 강조색, 카드 안 글자 정렬

**코드 외**
10. [ ] 직접 만든 발표 덱 준비, Udemy 요건 조사, ElevenLabs 요금제 확인, 기업 후속 질문, 팀 역할 정하기
11. [ ] 노션 문서(비전공 팀원용 시작 가이드, 작업 카드, 용어집): 데모 이후 조장이 요청

## 결정된 사항

| 날짜 | 결정 | 이유 |
|------|------|------|
| 10/17 | 씬 단위 파이프라인, 강의는 4분 상한(목표 아님), 섹션을 쪼개지 않음 | 부분 수정 요구, 챕터 단위로 끊겨야 이어 보기 쉬움 |
| 10/17 | 분량은 문장 수로 지시, 슬라이드 → 씬은 LLM이 후보 번호만 고름 | 모델이 글자 수를 못 셈, 원문에 없는 말이 섞이지 않게 |
| 10/17 | 렌더 검증은 프레임 PNG sha256 비교(편집 전에 기준 저장) | mp4 바이트는 매번 다름 |
| 10/18 | 씬은 1~4개 항목, 그림 슬라이드는 `image_focus`, 그림은 단계마다 자기 media로 복사하고 JSON에는 상대경로만 | 원본 보존, 경로 이탈 방지 |
| 10/18 | `--allow-length-warning`(기본 끔): 분량과 문장 50자 위반만 경고 통과, 마커 위반은 중단 | 한 씬 실패로 덱 전체가 멈추는 것 방지 |
| 10/19 | 템플릿 확대와 theme 구조, 씬 전환은 씬 안 페이드 아웃 | `-c copy` 유지, xfade 없음 |
| 10/20 | 표지와 title_only를 `section_title` 씬으로, 섹션 이름 정규화, 새 템플릿 3종은 원문이 한도 이하일 때만 선택 | 챕터 경계와 영상 다양성, 원문 자르지 않음 |
| 10/20 | 섹션마다 팔레트 4종, 서버는 색이 아니라 허용 ID만 전달 | 임의 색 입력 차단 |
| 10/21 | `deck_to_video`: 기본 mock, real은 명시와 확인(`--yes`), 상한, `status.json` 키 고정 | 비용 사고 방지, 웹이 같은 함수를 부름 |
| 10/21 | 웹은 항상 mock으로만, 진짜 음성은 서버에서 등록한 "예시 결과"로 보여 줌(복사 방식, 배지 표시) | 웹에서 크레딧이 나가는 사고 방지, 웹이 만든 것이 아님을 숨기지 않음 |
| 10/21 | 웹 화면은 최소 기능만, 디자인은 4단계 | 데모 우선, 팀원이 화면 단위로 맡기 쉽게 구조 분리 |

## 팀 협업 규칙

1. **브랜치**: `feature/이름-내용`(영어 소문자, 하이픈). 한 브랜치 = 한 가지 작업, PR로 main에 합치고 `git branch -d`.
2. **작업 시작 전 `git pull`.** 의존성이 바뀌었으면 `cd server && .venv/bin/pip install -e '.[dev]'`(Pillow, python-multipart, httpx 추가됨), `cd renderer && pnpm install`, 루트에서 `npm install`.
3. main 최신을 내 브랜치로: `git fetch origin` 후 `git merge origin/main`.
4. **force push 금지.**
5. **commit 전에 `git status`로 올라갈 파일 확인.** `.env`, `.venv`, `node_modules`, `tmp/`, `samples/media/`, 교재 PPT, `uv.lock`이 있으면 안 된다. `git add .` 대신 경로를 지정한다.
6. `git diff`가 `(END)`에서 멈추면 `q`, 또는 `git config --global core.pager cat`.
7. **Claude Code에 시킬 때**: 한 요청에 한 덩어리, 완료 기준과 함께. "계획부터 보여줘". 끝나면 `pytest`, `git status`, `git diff --stat`으로 직접 확인. **바뀌면 안 되는 테스트(골든, 프롬프트 해시 등)가 깨지면 고치지 말고 멈춰서 보고**하게 한다. 실제 호출은 사람이 직접 실행.
8. **렌더러를 고칠 때는 편집 전에 기준 프레임 해시를 먼저 저장**하고, 안 바뀌어야 하는 템플릿의 해시가 그대로인지 확인한다. 레거시 `TitleBullets.tsx`와 `Root.tsx`는 수정하지 않는다.
9. 프롬프트(`script.md`)는 기존 섹션 문구를 바꾸면 프롬프트 해시 테스트와 캐시가 깨진다. 새 섹션을 파일 끝에 추가하는 방식으로 고친다.
10. **Handoff.md는 조장만 수정한다.**

## 팀 역할 (채워 넣기)

| 이름 | 전공 | 담당 |
|------|------|------|
|  |  | PM, 문서, 기업 커뮤니케이션, Udemy |
|  |  | 백엔드 API, 작업 큐 |
|  |  | PPT 분석, 프롬프트, 품질 |
|  |  | Remotion 템플릿, 자막 |
|  |  | 웹 화면 |
| 임채진 | 정보통신 |  |

---

## 작업 로그

### 2026-10-21
- `deck_to_video` 한 줄 명령(안전장치, `--dry-run`, `status.json`), 웹 API(mock 전용), 웹 최소 화면과 예시 결과 등록
- `good_deck`을 진짜 대본과 음성으로 1회 생성, 웹 예시 결과로 등록

### 2026-10-19 ~ 10-20
- 표지와 구분 슬라이드를 `section_title` 씬으로, 섹션 이름 정규화
- 새 템플릿 `big_statement`, `definition`, `checklist`와 선택 규칙, 연속 방지
- 섹션마다 팔레트 4종, 흰 배경 템플릿의 세로 배치와 글자 크기 개선
- 서버 설치 확인(LibreOffice, poppler, 한글 폰트)

### 2026-10-17 ~ 10-18
- 서버 뼈대, PPTX 가져오기, Remotion 렌더러, 강조 큐, ElevenLabs와 Claude 연결, 강의 조립
- 그림 슬라이드 처리, 씬 1~4개 항목, `--allow-length-warning`, `image_focus`, `steps`, `cards`, `section_title`
