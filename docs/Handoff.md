# Handoff.md — 작업 인수인계 / 현재 상태

> v0.9 · 2026-10-23. 세션이 끝날 때마다 **"현재 상태"와 "다음 할 일"을 갱신**한다.
> 이 파일은 팀 전원이 건드려서 충돌이 가장 많이 난다. **조장만 수정**하고, 고치기 전에 `git pull`, 고친 뒤엔 바로 올린다.
> 팀원용 시작 안내(필독 규칙, 작업 방식, 영역별 요청문)는 노션 **"8팀 개발 가이드 (팀원 필독)"**에 있다.

---

## 현재 상태 (2026-10-23)

**제품 흐름이 끝까지 동작한다.** PPT를 올리면 기존 템플릿으로 영상이 나오고(웹은 mock, 진짜 음성은 CLI), 장면 JSON을 넣으면 새 **설명형 스타일**로 진짜 대본과 진짜 목소리까지 영상이 나온다.

- 테스트: pytest **1326개** 통과, 1개 skip (`cd server && .venv/bin/pytest -q`). 테스트는 실제 API를 부르지 않는다.
- **설명형 스타일(새로 추가)**: 흰 배경, 강의 하나에 색 하나(기본 navy), 선 아이콘, 말하는 순서대로 문장과 도식이 하나씩 나타나고, 장면 사이가 옆으로 이어진다. 템플릿 5종이 렌더러와 서버 모두에 있다.
- **기존 템플릿 8종은 그대로 둔다.** PPT 업로드 경로는 아직 기존 템플릿만 쓴다(설명형을 고르는 규칙은 다음 PR). 그림 화면(`image_focus`)과 표지/섹션 화면(`section_title`)은 설명형에 대응하는 것이 없다.
- 진짜 호출로 만든 결과: `good_deck`(7씬), 팀 덱(10씬, 262.3초, 웹 예시 등록), **설명형 예시**(`samples/explainer_example.json`, 7씬, 134.6초). 설명형 예시에서 마커 자리에 단어가 빠진 경우는 0이었다.
- **웹은 항상 mock으로만 돈다.** 진짜 음성은 CLI로 만든 폴더를 "예시 결과"로 등록해 보여 준다.

### 만들어진 것

| 영역 | 파일 | 한 줄 설명 |
|------|------|-----------|
| PPTX 가져오기 | `server/media/pptx_parse.py`, `pipeline/import_.py` | 글, 표, 그림, 노트, 글자 크기를 `slides.json`으로 |
| 슬라이드 → 씬 | `pipeline/slides_to_scenes.py` | 규칙 기반 템플릿 선택(기존 8종), 연속 방지, 섹션, 팔레트, 푸터와 제목 중복 제거 |
| 템플릿 계약 | `server/media/templates.py`, `server/media/explainer.py`, `server/media/text_budget.py` | 13종(기존 8 + 설명형 5). 설명형 글 길이 한도는 "가장 작은 글자 단계로 들어가는지" |
| 대본 생성 | `pipeline/script_gen.py`, `prompts/script.md` | Claude 대본, 마커 `{{e1}}..{{eN}}`. 설명형 규칙은 파일 끝 새 섹션. `--dry-run` 있음 |
| 발음 사전 | `server/media/pronunciation_ko.json`, `server/media/speech.py` | 음성으로 보낼 때만 영어 약어를 한글 발음으로(GET 겟, JSON 제이슨, HTTP 에이치티티피 등). 대본과 자막용 글자는 그대로 |
| 큐 계산 | `server/media/cues.py` | 마커 위치 × 음성 글자별 시각 = 강조 시각(발음 사전은 위치를 옮겨서 넣음, `cues.py` 자체는 그대로) |
| 씬 렌더 | `pipeline/scene.py`, `renderer/` | Remotion. 기존 8종(`LAYOUTS`) + 설명형 5종(`renderer/src/explainer/`, `EXPLAINER_LAYOUTS`). 씬마다 `timing.json` |
| 강의 조립 | `pipeline/lecture.py` | 섹션 우선, 4분 상한, 렌더 캐시. 설명형 들어오기/나가기 계산. `--dry-run`, 진짜 음성 전 확인 |
| 한 줄 실행 | `pipeline/deck_to_video.py` | PPTX → 영상. `status.json`, `deck_result.json`, 안전장치, `--dry-run` |
| 웹 | `server/api/`, `src/` | 업로드, 진행, 결과 재생, 예시 결과, 최근 작업. 항상 mock |
| 아이콘 | `renderer/src/icons/` | Lucide 1.54.0에서 226개만 저장소에 넣음(의존성 없음). `catalog.json`(이름, 분야, 뜻)이 기준 |
| 공용 기대값 | `shared/explainer_text_budget_cases.json` | 렌더러(TypeScript)와 서버(Python)의 글 길이 계산이 같은지 56개 예시로 확인 |

### 설명형 템플릿 5종

| 템플릿 | 화면 | 항목(큐) | 추가 필드 |
|--------|------|----------|-----------|
| `explain_lines` | 짧은 문장이 하나씩, 옆에 아이콘, 핵심어 밑줄 | 문장 1~4개(문장당 2줄, 합계 6줄) | `icons`, `marks`, `tones` |
| `explain_fanout` | 중심 개념에서 항목으로 화살표가 뻗음 | 항목 2~4개 | `hub`(마커 없음), `icons`, `tones` |
| `explain_table` | 행 × 열 비교 표, 칸은 체크/엑스/빈칸 | 행 2~4개 | `columns`(마커 없음), `cells`, `tones` |
| `explain_flow` | 단계가 화살표로 이어짐, 화살표가 먼저 그려짐 | 단계 2~4개 | `icons`, `tones` |
| `explain_callout` | 큰 라벨(중요, 주의)과 문장, 핵심어 밑줄 | 문장 1~2개 | `badge`(마커 없음), `marks`, `tone` |

- 글자 크기는 단계 2~3개(예: 중심 개념 56 → 48 → 42px)이고, 한도를 넘는 입력은 서버가 거절한다. 여백은 안쪽 28px 이상, 글 끝과 안전 영역 끝 사이 40px 이상.
- 목록 밖 아이콘 이름과 문장 안에 없는 밑줄 핵심어는 거절하지 않고 null과 경고(`icon_unknown`, `mark_dropped`).
- 장면 사이 전환: 씬 끝에 내용이 왼쪽으로 밀려 나가고(18프레임), 다음 씬은 오른쪽에서 들어온다(18프레임). **덱 안에서 앞뒤 씬이 설명형일 때만** 켠다(강의 경계는 보지 않음). 이웃이 기존 템플릿이면 기존 페이드.
- 대본 규칙(설명형): 화면 문장을 그대로 읽지 말고 풀어 말한다. 마커 바로 뒤에 밑줄 핵심어(없으면 가장 중요한 낱말)를 직접 말한다. 마커 뒤에 조사만 오면 안 된다.

### 실행 방법 (저장소 루트에서, 기본은 전부 mock = 무료)

```bash
P=server/.venv/bin/python
# PPTX 하나를 영상으로(기존 템플릿)
$P -m pipeline.deck_to_video samples/good_deck.pptx --out tmp/dtv_good --dry-run
$P -m pipeline.deck_to_video samples/good_deck.pptx --out tmp/dtv_good
# 장면 JSON으로(설명형 포함)
$P -m pipeline.script_gen samples/explainer_example.json --out tmp/ex/script --dry-run
$P -m pipeline.script_gen samples/explainer_example.json --out tmp/ex/script
$P -m pipeline.lecture tmp/ex/script/scenes.json --out tmp/ex/lecture --dry-run
$P -m pipeline.lecture tmp/ex/script/scenes.json --out tmp/ex/lecture
# 진짜 호출(키 관리자만). lecture와 deck_to_video는 실행 전에 글자 수를 보여 주고 확인을 받는다
$P -m pipeline.script_gen <scenes.json> --out <폴더> --llm real --allow-length-warning
$P -m pipeline.lecture <scenes.json> --out <폴더> --tts real --voice JBFqnCBsd6RMkjVDRZzb
```

- 같은 `--out`으로 다시 실행하면 완료된 단계와 캐시를 재사용한다. 코드를 고친 뒤 다시 볼 때는 새 폴더를 쓴다.
- 안전: 진짜 음성은 `--voice` 필수, 확인 질문(`--yes` 없이 비대화형이면 종료), 글자 상한 `--max-chars`(기본 2,500).
- 렌더 동시 작업 수: 환경 변수 `RENDER_CONCURRENCY`(기본 min(2, 코어 수)). 프레임은 동시 작업 수와 상관없이 같다.
- **웹 화면 보기**: 터미널 1 `cd server && .venv/bin/python -m api.serve`(8000), 터미널 2 `npm run dev`(3007). VS Code Ports에서 3007만 Forward(Private). Public 금지.
- 진짜 음성 결과를 웹 "예시 결과"로 등록: `$P -m api.register_result "$PWD/<결과 폴더>" --name "표시 이름"`(서버에서만). 지우기: `--remove <job_id>`.
- 렌더러 글 길이 계산 확인: `node renderer/scripts/check-text-budget.mjs`(공용 기대값과 비교).

### 공용 서버 사용 규칙 (10/23 사고 뒤 정함)

`dev-server-01`은 팀이 같이 쓰고, **계정마다 CPU 3개(`cpu.max`), 메모리 `memory.high` 5 GiB, `memory.max` 8 GiB 상한**이 있다. 상한에 닿으면 강제 감속으로 load가 수십까지 오르고 SSH와 VS Code 연결이 끊긴다(10/23 load 53).

1. **렌더는 한 번에 1개.** 여러 개를 동시에 띄우지 않는다. 렌더와 pytest, typecheck도 동시에 돌리지 않는다.
2. 렌더를 많이 하는 확인 작업(프레임 해시 비교 등)은 명령 앞에 `nice -n 15 ionice -c3`, 프레임은 `/dev/shm/<계정>_<작업>`에 쓰고 해시를 뽑은 뒤 바로 지운다. 대표 프레임만 `tmp/`로 복사.
3. 시작 전에 1분 load(`uptime` 첫 숫자) 16 이하, 프로그램 메모리(`memory.stat`의 `anon`) 3 GiB 이하, 전체(`memory.current`) 4.5 GiB 이하인지 본다. `memory.current`에는 비울 수 있는 파일 캐시가 들어 있어 실제보다 크게 나온다.
4. VS Code 설정 **Remote [SSH: cheonan]** 탭에서 `Files: Watcher Exclude`에 `**/tmp/**`를 넣는다(렌더 사진을 감시하느라 느려지는 것 방지). Mac 쪽 **User** 탭에서 `Remote.SSH: Connect Timeout`을 60으로.
5. **연결이 끊기면**: Mac 터미널에서 `ssh cheonan` → `uptime`. 내 렌더가 원인이면 **이전 Claude부터** 끈다(`pkill -u <계정> -x claude`, 연결이 끊겨도 서버의 Claude는 계속 일하며 렌더를 다시 띄운다). 그다음 내 렌더(`pkill -9 -u <계정> -f "render_all|xargs -P|remotion-cli.js render|chrome-headless-shell"`). 다시 붙으면 Claude Code 탭을 닫고 사이드바 세션 목록에서 대화를 다시 연다.
6. 명령은 프롬프트가 `user07@dev-server-01`(서버)인지 확인하고 입력한다. Mac 터미널에서는 `ssh cheonan`이 먼저다.

## 비용과 키 규칙

| 항목 | 상태 |
|------|------|
| ElevenLabs | 무료 플랜 월 10,000크레딧. 10/21 잔액 5,413자 실측 뒤 설명형 예시 약 995자와 씬 다시 만들기 약 150자 사용 → **약 4,250자(추정, 사이트에서 확인)**. 같은 음성 글자는 캐시를 쓴다 |
| ElevenLabs 요금제 | Starter(첫 달 1달러, 이후 월 6달러)는 목소리 복제와 약 세 배 분량. 실제 강의를 많이 만드는 달에 검토. 상업 이용(Udemy) 조건은 결제 전에 약관 확인. 기업 규모(하루 60장, 월 약 36만 자)는 더 큰 플랜이 필요 |
| Claude API | 선불 5달러, 누적 약 $0.1 미만(추정). 기본 모델 `claude-haiku-5-5` |
| Claude Code 사용량 | 세션 한도가 있다(10/23 한도 도달). 대화가 길어지면 다시 읽는 양이 커지니 **PR 하나마다 새 대화**, 요청문에 "답은 짧게" |
| 음성 글자당 시간 | 진짜 약 0.135초, mock 0.18초 |

1. **키는 서버 루트 `.env`에만.** 채팅, 스크린샷, Claude Code 대화에 붙이지 않는다.
2. **진짜 호출(`--llm real`, `--tts real`)은 조장만.** 팀원은 mock. 웹 API는 항상 mock.
3. 키가 노출되면 폐기하고 새로 발급. 진짜 호출 전에 `--dry-run`. 자동 충전은 끈다.
4. 저작권 자료(교재 PPT, 인터넷 이미지)는 저장소와 외부 API에 넣지 않는다. 시험 자료는 직접 만든 것만.
5. 저장소에 올리지 않는 것: `.env`, `tmp/`, `samples/media/`, `server/uv.lock`(각자 `.git/info/exclude`에 넣어 숨김), `.claude/`, 팀 덱 원본(`tmp/decks/`).

## 기업과 정한 것 (10/23)

| 질문 | 답 |
|------|----|
| PPT는 누가 만드나 | **AI가 PPT까지 만들어 주는 방향.** 주제(와 참고 자료)를 넣으면 PPT와 영상을 만든다 |
| 참고 자료 | **넣을 수 있는 구조로 만든다.** 시험 자료는 우리가 임의로 준비(저작권 없는 직접 쓴 자료) |
| 예시 자료 | 기업이 줄 수 있는 것은 인터뷰 때 받은 예시 영상뿐 |
| 수정 기능 | 우리 도구로 만든 영상을 웹 "최근 작업"에서 다시 열어 장면 단위로 고친다. 다른 곳에서 만든 mp4는 고칠 수 없다 |

## 막힌 것 / 확인 필요

| 항목 | 상태 | 영향 |
|------|------|------|
| 평가 방식, 서버 외부 접속 | 미확인 | 결과 제출 방식 |
| Remotion 라이선스 | 미확인 | 영리 목적 사용 시 유료일 수 있음 |
| ElevenLabs 상업 이용 | 약관 확인 필요 | Udemy 업로드 전 |
| 작업 보관 기간 | 서버는 작업을 최대 100개 보관 | 수정 기능에서 "예전 영상 다시 열기"를 약속하려면 정책 필요 |

### 알려진 한계

- **PPT 업로드 경로는 설명형을 아직 안 쓴다.** 서버 2 PR에서 고르는 규칙을 만든다.
- 표와 도형이 많은 슬라이드는 영상에서 빠지거나 글만 남는다(`slide_image` 미구현, ⑤ 영역). 화살표 위 짧은 글자가 카드가 되고, 위쪽 작은 소제목이 제목으로 잡힌다.
- 대본: 길이 흔들림(재요청 많음), 문장 사이 띄어쓰기 누락("감추고필요한"), 기존 템플릿 프롬프트에는 마커 단어 누락 방지 규칙이 없다(설명형에만 있음). 표 장면에서 마커 뒤가 행 이름이 아닌 경우가 있다. 강의 1편짜리에도 "다음 강의에서 만나요"로 끝날 수 있다. → ⑥ 영역
- 영어 약어 발음은 사전에 있는 것만 고쳐진다. 이상하게 들리는 단어를 찾으면 `pronunciation_ko.json`에 추가한다.
- 어두운 섹션 화면과 흰 설명형 화면 사이는 컷으로 넘어간다(선택 과제).
- 제품 렌더 경로는 씬마다 webpack 번들을 새로 만든다(씬당 약 2초). 재사용은 이득이 작아 보류.
- 흰 배경 기존 템플릿은 팔레트가 바뀌어도 포인트 색만 바뀐다. `TitleBullets.tsx`(레거시)와 `Root.tsx`는 수정 금지.
- 웹: 인증 없음(Private 전달만), 동시 실행 1개, 섹션 이름이 응답에 포함, 같은 이름 작업 구분이 어려움.
- emf/wmf 그림 미지원, 코드 슬라이드는 임시 휴리스틱.

### 렌더러 FFmpeg 제약 (Remotion 내장 빌드)

- 없는 것: `subtitles`, `drawtext`, `overlay`, `xfade`, `fade` → 자막은 Remotion 화면 위에 얹고, 씬 사이 크로스 디졸브는 없다.
- 서버에 FFmpeg가 따로 없어 `npx remotion ffmpeg`, `npx remotion ffprobe`를 쓴다.

## 팀 역할 (7개 영역)

| # | 영역 | 담당 | 비고 |
|---|------|------|------|
| ① | 웹 화면 꾸미기 | | `src/`. 진행바 폭, 같은 이름 작업 구분 등 |
| ② | 영상 템플릿 개선 + 텍스트로 PPT 만들기 | **조장** | 설명형 스타일, 생성 경로 |
| ③ | 수정 기능 | | 장면 단위 다시 만들기, 웹 편집 화면, 보관 정책 |
| ④ | 자막 | | 켜고 끄기. `timing.json`(원래 글자별 시각)을 쓴다. 설명형은 기본 끔 |
| ⑤ | PPT 분석 개선 | | `slide_image`, 제목 글자 크기, 화살표 글자 |
| ⑥ | 대본 품질 | | 띄어쓰기, 길이, 기존 템플릿 마커 규칙, 발음 사전 늘리기 |
| ⑦ | 점검 보고서와 회귀 세트 | | 여러 덱을 한 번에 비교 |

- 겹치는 파일: `Scene.tsx`, `types.ts`, `templates.py`(②④⑤), `lecture.py`(③④), `src/`(①③⑦). 먼저 끝난 PR이 Merge된 뒤 다음 사람이 `main`을 받는다.
- 이름은 노션 가이드의 표에 적는다.

## 다음 할 일

**② 조장 (순서대로)**
1. [ ] 서버 2: PPT 업로드 경로에서 설명형 장면 고르기, 아이콘 자동 선택(`catalog.json` 안에서만), 강의 하나에 색 하나
2. [ ] 생성 1: 참고 자료 읽기(TXT, MD, 글이 있는 PDF, PPTX, 분량 상한)
3. [ ] 생성 2: 주제와 자료 → 목차(출처 표시) → 사람 확인
4. [ ] 생성 3: 목차 → 설명형 장면 → 기존 대본, 음성, 렌더로 영상
5. [ ] 생성 4: PPT 파일 내보내기
6. [ ] 선택: 어두운 화면과 흰 화면 사이 전환, 설명형용 그림 화면과 섹션 화면

**팀원 영역(①, ③~⑦)**: 노션 영역별 페이지의 요청문으로 시작. 렌더하는 작업은 위 공용 서버 규칙을 요청문에 넣는다.

**코드 외**: Udemy 요건 조사, ElevenLabs 요금제와 상업 이용, Remotion 라이선스, 시험용 참고 자료 작성(가상 회사 매뉴얼 등, 비전공 팀원 추천).

## 결정된 사항

| 날짜 | 결정 | 이유 |
|------|------|------|
| 10/17 | 씬 단위 파이프라인, 강의 4분 상한, 섹션을 쪼개지 않음 | 부분 수정 요구, 챕터 단위 |
| 10/17 | 분량은 문장 수로 지시, 슬라이드 → 씬은 규칙 기반 | 모델이 글자 수를 못 셈, 원문 밖 내용 방지 |
| 10/17 | 렌더 검증은 프레임 PNG sha256 비교(편집 전에 기준 저장) | mp4 바이트는 매번 다름 |
| 10/18 | `--allow-length-warning`: 길이 위반만 경고 통과, 마커 위반은 중단 | 한 씬 실패로 덱 전체가 멈추는 것 방지 |
| 10/19~20 | 기존 템플릿 8종, 섹션별 팔레트 | 다양성, 챕터 경계 |
| 10/21 | 웹은 항상 mock, 진짜 음성은 예시 결과로 등록 | 비용 사고 방지 |
| 10/21 | 실제 덱 문제(표지, 3연속, 푸터, 제목 중복, 폭 넓은 문장)까지 고치고 `slide_image` 보류 | 기능 우선 |
| 10/23 | **설명형 스타일 추가, 기존 8종은 유지**(삭제 대신 나중에 스타일 선택) | 그림과 섹션 화면은 설명형에 없음, 업로드 경로 보호 |
| 10/23 | 강의 하나에 색 하나(기본 navy). burgundy, orange는 경고 빨강과 가까워 설명형에 비권장 | 참고 영상처럼 통일감 |
| 10/23 | 아이콘은 Lucide 1.54.0에서 쓸 것만 저장소에(226개), 뜻이 확실한 것만. 목록 밖은 null | 결정성, 라이선스 단순, 뜻이 틀린 아이콘 방지 |
| 10/23 | 글 길이 한도 = 가장 작은 글자 단계로 들어가는지. 렌더러와 서버는 공용 예시 파일로 같은 결과 확인 | 넘침 방지, 두 구현의 어긋남 방지 |
| 10/23 | 전환은 덱 안 앞뒤 씬이 설명형인지로 정함(강의 경계 무시) | 강의 조립은 다시 렌더하지 않는 규칙 유지 |
| 10/23 | 발음은 음성으로 보낼 때만 사전으로 바꿈, 자막용 `timing.json`은 항상 씀 | 대본과 자막은 원래 글자 유지, 자막 담당이 쓰기 쉽게 |
| 10/23 | 렌더 동시 작업 수 기본 2, `lecture`도 진짜 음성 전 확인과 글자 상한 | 공용 서버 상한, 비용 사고 방지 |
| 10/23 | AI가 PPT까지 생성, 참고 자료를 넣을 수 있는 구조. 생성 경로는 처음부터 설명형 장면을 만든다 | 기업 요구, PPT를 거꾸로 읽는 손실 제거 |

## 팀 협업 규칙

1. **main에서 작업하지 않는다.** 작업 전 `git checkout main`, `git pull`, 새 브랜치 `feature/이름-내용`. 한 브랜치 = 한 작업.
2. 의존성이 바뀌면 `cd server && .venv/bin/pip install -e '.[dev]'`, `cd renderer && pnpm install`, 루트 `npm install`.
3. 작업 중 main이 바뀌면 `git fetch origin` 후 `git merge origin/main`. **force push 금지.**
4. **commit 전 `git status`로 확인, `git add .` 금지(경로 지정).** VS Code의 파란 Commit 버튼은 누르지 않는다(모든 변경을 커밋할 수 있음).
5. **PR은 올리고 Merge는 조장.** Merge 후 `git checkout main`, `git pull`, `git branch -d`.
6. **Claude Code**: PR 하나마다 새 대화, "계획부터", 보호 테스트(골든, 프롬프트 해시, `test_three_item_compat`, `test_templates`, `test_cues`, `test_pptx_parse`, 렌더러 프레임 해시)가 깨지면 멈추고 보고. 보고의 숫자는 내 터미널에서 직접 확인한다(이전 대화가 실행하지 않은 확인 결과를 문서에 적은 일이 있었음).
7. 렌더러를 고칠 때는 편집 전에 기준 프레임 해시를 저장하고, 바뀌면 안 되는 렌더가 전부 같은지 숫자로 확인한다.
8. `script.md`는 기존 섹션 문구를 바꾸지 않고 파일 끝에 새 섹션을 추가한다(프롬프트 해시 테스트).
9. 렌더를 하는 작업은 위 **공용 서버 사용 규칙**을 요청문에 넣는다.
10. **Handoff.md는 조장만 수정한다.**

---

## 작업 로그

### 2026-10-22 ~ 10-23
- 역할을 7개 영역으로 나누고 노션 가이드(필독 규칙, 작업 방식, 영역별 요청문) 작성
- 설명형 스타일: 렌더러 템플릿 5종과 아이콘 226개, 글 길이 계산, 장면 사이 옆으로 이동 전환
- 서버: 설명형 계약 등록, 대본 규칙, 전환 계산, 예시 강의를 진짜 대본과 음성으로 생성(7씬, 134.6초)
- 발음 사전, `timing.json`, 렌더 동시 작업 수 설정, `lecture` 안전장치
- 공용 서버 부하 사고(load 53): 원인(계정 CPU 3개, 메모리 상한, 동시 렌더)을 찾아 렌더 규칙을 정함
- 기업 확인: AI가 PPT까지 생성, 참고 자료를 넣는 구조

### 2026-10-21
- `deck_to_video`, 웹 API와 웹 화면, 팀 덱 실제 시험(표지, 3연속, 푸터, 제목 중복, 폭 넓은 문장 수정), 팀 덱 진짜 음성 영상

### 2026-10-17 ~ 10-20
- 파이프라인 뼈대, PPTX 가져오기, Remotion 렌더러, 강조 큐, 진짜 대본과 음성 연결, 강의 조립, 기존 템플릿 8종과 팔레트
