# Handoff.md — 작업 인수인계 / 현재 상태

> v1.2 · 2026-10-27. 세션이 끝날 때마다 **"현재 상태"와 "다음 할 일"을 갱신**한다.
> 이 파일은 팀 전원이 건드려서 충돌이 가장 많이 난다. **조장만 수정**하고, 고치기 전에 `git pull`, 고친 뒤엔 바로 올린다.
> 팀원용 시작 안내(필독 규칙, 작업 방식, 영역별 요청문)는 노션 **"8팀 개발 가이드 (팀원 필독)"**에 있다.

---

## 현재 상태 (2026-10-24)

**계획한 기능이 모두 동작한다(CLI 기준).** 두 가지 흐름이 있다.

```
[흐름 A] PPT 업로드  → 슬라이드 분석 → (classic 또는 설명형) 장면 → 대본 → 음성 → 영상
[흐름 B] 주제 + 참고 자료 → 목차(출처 표시) → 사람이 확인하고 승인 → 설명형 장면 → 대본 → 음성 → 영상 + 고칠 수 있는 PPT
```

- 테스트: pytest **1622개** 통과, 1개 skip (`cd server && .venv/bin/pytest -q`). 테스트는 실제 API를 부르지 않는다.
- **흐름 B 진짜 실행**: 가상 회사 보안 수칙(시험 자료) → 승인된 목차 12개 → 14씬, 강의 2편 263.5초, 설명형 5종이 고르게 섞임. 회사만의 규칙 8개가 화면과 대본에 모두 들어감(8/8), 자료에 없는 숫자 0개.
- **흐름 A 설명형**: 팀 덱(10장)을 `--style explainer`로 진짜 실행 → 10씬, 255.1초. classic(262.3초)보다 화면이 낫다는 피드백.
- **목소리 정리(10/24)**: 듣기 비교 끝에 **기존 남자 목소리(`JBFqnCBsd6RMkjVDRZzb`), 속도 1.0, 안정성 0.7**로 결정. "숨을 안 쉬고 급하게 읽는다"는 문제는 음성을 오려 붙이지 않고 **대본 쉼표 규칙**으로 해결. 한국어 단어 발음은 사전으로 하나씩 고친다.
- **웹(PR #56, 10/26)**: "문서로 만들기"(흐름 B)가 웹에 들어갔다. 문서(.pdf .txt .md) 업로드 → 목차와 출처 확인 → "이 목차로 영상 만들기"(승인) → 영상 재생과 "PPT 받기". PPT로 만들기(흐름 A)와 탭 두 개. 새 업로드 화면 디자인과 갤러리(`docs/Design.md`). **웹은 항상 mock**이고, 목차는 **보고 승인만** 되며 직접 고치기는 아직 없다. 설명형 스타일 선택은 웹에 없다.
- **자막(PR #57, 10/27)**: `deck_to_video --subtitles off|file|burn`(기본 off). `file`은 강의마다 `lecture_N.srt`와 `.vtt`, `burn`은 화면 아래에 자막까지. 자막 글자는 `timing.json`의 **원래 글자**라 발음 사전의 영향이 없다. **흐름 B(`outline_to_video`)에는 아직 없고, 웹에서 켜는 버튼도 없다.**
- **구조 그림**: `docs/Workflow.svg`, `Workflow.png`, `Workflow.md`가 v0.4(입구 두 개, 장면 정보에서 합류, 대본 확인·수정 계획). 이 문서를 읽을 때 같이 본다.

### 만들어진 것

| 영역 | 파일 | 한 줄 설명 |
|------|------|-----------|
| PPTX 가져오기 | `server/media/pptx_parse.py`, `pipeline/import_.py` | 글, 표, 그림, 노트, 글자 크기 |
| 슬라이드 → 씬 | `pipeline/slides_to_scenes.py` | 규칙 기반. `--style classic|explainer`(기본 classic). explainer면 설명형으로 옮기고(안 맞으면 원문을 자르지 않고 classic 유지), 강의 전체 navy, 아이콘 선택 |
| 아이콘 고르기 | `server/media/icon_pick.py`, `prompts/icons.md` | mock은 `catalog.json` 뜻으로 규칙 선택, real은 덱당 Claude 1회. 애매하면 없음 |
| 참고 자료 읽기 | `pipeline/sources.py`, `server/media/source_parse.py` | TXT(UTF-8/CP949/EUC-KR), MD, 글이 있는 PDF, PPTX → 출처 조각 `sources.json` |
| 목차 | `pipeline/outline.py`, `pipeline/outline_md.py`, `prompts/outline.md` | 주제와 자료 → 목차(핵심 내용마다 출처 조각 id) → `outline.md`를 사람이 고치고 `apply --approve` |
| 목차 → 장면 → 영상 | `pipeline/outline_to_scenes.py`, `pipeline/outline_to_video.py`, `prompts/scenes_from_outline.md` | 승인된 목차만 받음. 덱당 Claude 1회로 설명형 장면 구성, 장면마다 인용 조각을 대본 근거로 |
| PPT 내보내기 | `pipeline/scenes_to_pptx.py`, `server/media/pptx_icons.py` | 장면 하나 = 슬라이드 하나, 노트 = 대본. 글상자, 도형, 표(그림 0개), 아이콘은 자유형 도형 |
| 템플릿 계약 | `server/media/templates.py`, `explainer.py`, `text_budget.py` | 13종(기존 8 + 설명형 5). 글 길이 한도 = 가장 작은 글자 단계로 들어가는지 |
| 대본 | `pipeline/script_gen.py`, `prompts/script.md` | Claude 대본, 마커 `{{eN}}`. 설명형 규칙과 도입(`guide:preview`), 정리(`guide:recap`) 규칙은 파일 끝 새 섹션 |
| 발음 사전 | `server/media/pronunciation_ko.json`, `speech.py` | 음성으로 보낼 때만 바꿈. `words`(영어 약어, 예: GET 겟)와 `phrases`(한국어 구절, 예: 넣으면 너으면, 파쇄함 B 파쇄함 비, 어절 첫머리에서만). 대본과 자막용 `timing.json`은 원래 글자 |
| 목소리 설정과 비교 | `providers/tts/voice_config.py`, `pipeline/voice_compare.py` | `.env`의 `ELEVENLABS_DEFAULT_VOICE_ID`, `_SPEED`, `_STABILITY` 등. 같은 씬을 목소리와 설정별로 만들어 비교 |
| 렌더와 조립 | `pipeline/scene.py`, `pipeline/lecture.py`, `renderer/` | Remotion. 설명형 전환(덱 안 앞뒤가 설명형일 때만). `RENDER_CONCURRENCY`(기본 2) |
| 한 줄 실행 | `pipeline/deck_to_video.py`, `pipeline/outline_to_video.py` | `--dry-run`, 진짜 호출 전 확인, `--max-scenes`, `--max-chars` |
| 점검 도구 | `scripts/check_outline_rules.py`, `scripts/check_video_rules.py` | 시험 자료의 회사 규칙 8개가 목차와 영상에 들어갔는지, 근거에 없는 숫자 후보 |
| 웹 | `server/api/`, `src/` | PPT로 만들기, 문서로 만들기(`api/doc_flow.py`, 목차 확인·승인, PPT 받기), 진행, 재생, 갤러리(보기 전용). 항상 mock |
| 자막 | `server/media/subtitles.py`, `renderer/src/subtitle/Subtitle.tsx` | 문장별 시각, 화면 자막(burn), 강의별 SRT·VTT. 기본 꺼짐. PPT로 만들기에만 |

### 설명형 템플릿 5종

| 템플릿 | 화면 | 항목(큐) | 추가 필드 |
|--------|------|----------|-----------|
| `explain_lines` | 짧은 문장이 하나씩, 아이콘, 핵심어 밑줄 | 문장 1~4개(합계 6줄) | `icons`, `marks`, `tones` |
| `explain_fanout` | 중심 개념에서 항목으로 화살표 | 항목 2~4개 | `hub`(마커 없음), `icons`, `tones` |
| `explain_table` | 행 × 열 비교 표(체크/엑스/빈칸) | 행 2~4개 | `columns`(마커 없음), `cells`, `tones` |
| `explain_flow` | 단계가 화살표로 이어짐 | 단계 2~4개 | `icons`, `tones` |
| `explain_callout` | 큰 라벨(핵심, 주의)과 문장 | 문장 1~2개 | `badge`(마커 없음), `marks`, `tone` |

- 대본 규칙: 화면 문장을 그대로 읽지 말고 풀어 말한다. 마커 바로 뒤에 밑줄 핵심어(없으면 가장 중요한 낱말)를 직접 말한다. 마커 뒤 조사만 금지.
- 목록 밖 아이콘과 문장에 없는 밑줄 핵심어는 null과 경고(거절하지 않음).

### 실행 방법 (저장소 루트에서, 기본은 전부 mock = 무료)

```bash
P=server/.venv/bin/python
# 흐름 A: PPT → 영상
$P -m pipeline.deck_to_video <pptx> --out tmp/a --style explainer --dry-run
$P -m pipeline.deck_to_video <pptx> --out tmp/a --style explainer
# 흐름 B: 주제 + 자료 → 목차 → 승인 → 영상과 PPT  (server 폴더에서 실행하는 예)
cd server
.venv/bin/python -m pipeline.sources <자료 파일...> --out ../tmp/b_src
.venv/bin/python -m pipeline.outline --topic "주제" --sources ../tmp/b_src/sources.json --audience "대상" --minutes 5 --out ../tmp/b_outline
#   ../tmp/b_outline/outline.md 를 사람이 읽고 고친 뒤 승인
.venv/bin/python -m pipeline.outline_md apply ../tmp/b_outline/outline.md --sources ../tmp/b_src/sources.json --approve --by 이름
.venv/bin/python -m pipeline.outline_to_video --outline ../tmp/b_outline/outline.json --sources ../tmp/b_src/sources.json --out ../tmp/b_video --pptx --dry-run
# 진짜 호출(키 관리자만): --llm real --tts real --voice <보이스ID> --allow-length-warning, 씬이 12개를 넘으면 --max-scenes
# PPT만(음성과 렌더 없이): outline_to_scenes → script_gen → scenes_to_pptx <scenes.json 또는 폴더> --out x.pptx
# 점검: scripts/check_outline_rules.py, scripts/check_video_rules.py
# 목소리 비교(씬 하나): pipeline.voice_compare <scenes.json> --scene N --voices <ID...> --out <폴더> --tts real (먼저 --dry-run)
# 흐름 B 대본만 새로 만들기: outline_to_video ... --llm real --tts mock (script_gen을 직접 돌리면 도입·정리 장면 규칙이 빠져 멈춘다)
```

- 자료 없이 주제만 넣어도 된다. 그러면 핵심 내용이 "출처 없음(AI 지식)"으로 표시되고 사람 확인이 더 중요해진다.
- 승인 뒤 `outline.md`나 자료가 바뀌면 다음 단계가 거절한다(해시 확인). 사람이 고친 `outline.md`는 `--force` 없이 덮어쓰지 않는다.
- 같은 `--out`으로 다시 실행하면 끝난 단계와 캐시를 재사용한다. **Claude 응답도 캐시되므로, 실패한 실행을 같은 입력으로 다시 돌리면 같은 실패가 나온다.** 원인을 고친 뒤에 다시 돌린다.
- 웹: 터미널 1 `cd server && .venv/bin/python -m api.serve`, 터미널 2 `npm run dev`, Ports에서 3007만 Private으로 전달.

### 공용 서버 사용 규칙

`dev-server-01`은 팀이 같이 쓰고 **계정마다 CPU 3개, 메모리 `memory.high` 5 GiB 상한**이 있다. 상한에 닿으면 load가 수십까지 오르고 SSH와 VS Code가 끊긴다(10/23 load 53).

1. **렌더는 한 번에 1개.** 렌더와 pytest, typecheck를 동시에 돌리지 않는다.
2. 렌더를 많이 하는 확인 작업은 `nice -n 15 ionice -c3`, 프레임은 `/dev/shm/<계정>_<작업>`에 쓰고 해시 뒤 바로 지운다.
3. 시작 전 1분 load 16 이하, `memory.stat`의 `anon` 3 GiB 이하, `memory.current` 4.5 GiB 이하.
4. VS Code Remote 설정 `Files: Watcher Exclude`에 `**/tmp/**`, Mac 쪽 `Remote.SSH: Connect Timeout` 60.
5. **연결이 끊기면**: Mac 터미널에서 `ssh cheonan` → `uptime`. 내 렌더가 원인이면 이전 Claude부터(`pkill -u <계정> -x claude`), 그다음 렌더를 끈다. 노트북이 잠들어도 끊긴다. 다시 붙으면 Claude Code 탭을 닫고 세션 목록에서 다시 연다.
6. **git 명령은 저장소 루트(`~/Team-project$`)에서.** `server` 안에서 `git add server/...`를 치면 아무것도 안 올라간다(10/24 빈 PR 사례).

## 비용과 키 규칙

| 항목 | 상태 |
|------|------|
| ElevenLabs | **Starter 플랜(10/23 가입, 첫 달 1달러, 이후 월 6달러 자동 결제)**. 10/23 잔액 33,622자 → 흐름 B 진짜 실행과 10/24 목소리 비교로 약 4,000자 사용 → **약 28,000자(추정, 사이트에서 확인)**. 목소리 복제 가능. 상업 이용 조건은 약관 확인 필요 |
| Claude API | 선불, 누적 약 $0.2 미만(추정). 기본 모델 `claude-haiku-5-5`. 흐름 B 한 편에 약 26회 호출 |
| OpenRouter | 20달러 크레딧 보유. Claude는 지금처럼 Anthropic 직접 연결을 쓰고(코드 변경 없음), OpenRouter는 **AI 이미지 생성 등 지금 못 하는 일**에 아껴 둔다. 사용 기한 확인 필요 |
| Claude Code | 세션 사용량 한도가 있다. **PR 하나마다 새 대화**, 요청문에 "답은 짧게" |
| 규모 추정 | 60장 한 편: Claude 약 $0.1~0.3, ElevenLabs 약 12,000자. 하루 한 편이면 월 약 36만 자 → 더 큰 플랜 필요 |

1. 키는 서버 루트 `.env`에만. 채팅, 스크린샷, Claude Code 대화에 붙이지 않는다.
2. **진짜 호출은 조장만.** 팀원은 mock. 웹은 항상 mock.
3. 진짜 호출 전에 `--dry-run`. 자동 충전은 끈다.
4. 저작권 자료는 저장소와 외부 API에 넣지 않는다. 시험 자료는 직접 만든 것만(`samples/sources/`는 가상 회사 "모래시계소프트" 자료이고, 모래톡, 모래금고, MS-GUEST 등은 지어낸 이름).
5. 올리지 않는 것: `.env`, `tmp/`, `samples/media/`, `server/uv.lock`, `.claude/`, 팀 덱 원본.

## 기업과 정한 것

| 질문 | 답 |
|------|----|
| PPT는 누가 만드나 | AI가 PPT까지 만들어 주는 방향 → **흐름 B로 구현(CLI)** |
| 참고 자료 | 넣을 수 있는 구조로, 시험 자료는 우리가 임의로 준비 → 구현 |
| 수정 기능 | 우리 도구로 만든 영상을 "최근 작업"에서 다시 열어 장면 단위로 고침. 다른 곳의 mp4는 불가 |
| 영상 방식 질문에 대한 답 | 영상은 Remotion(오픈소스)으로 서버에서 직접 만들고, 외부 API는 대본(Claude)과 음성(ElevenLabs)만 |

## 막힌 것 / 확인 필요

| 항목 | 상태 |
|------|------|
| Remotion 라이선스 | 미확인. 영리 기업 사용 시 유료일 수 있음 |
| ElevenLabs 상업 이용 | Starter 약관 확인 필요(Udemy 업로드 전) |
| 작업 보관 기간 | 서버는 작업 최대 100개. 수정 기능에서 다시 열기를 약속하려면 정책 필요 |
| 대본 말투 | 기업 교육에 맞게 통일(은석). `script.md` 기존 문구를 이번에만 고쳐도 됨, 프롬프트 해시 테스트는 이유를 적고 같이 갱신. 진짜 대본 전후 비교는 조장이 돌림 |
| 평가 방식, 서버 외부 접속 | 미확인 |

### 알려진 한계

- **목소리**: 발음 사전에 없는 한국어 활용형은 아직 어색할 수 있다(예: "넣을지"가 "넣흘지"처럼 들림). 들리면 `phrases`에 한 줄씩 추가한다. 문장 사이 쉼을 음성 편집으로 넣는 실험(break, split)은 부자연스러워서 뺐다(`tmp/pause_experiment.patch`에 보관). 씬 사이 톤 이어 주기(`ELEVENLABS_CONTEXT_CHARS`)는 기본 꺼짐.
- **흐름 B**: 목차가 분량을 1~2개 넘기기도 한다(경고만). 장면 구성 첫 응답이 JSON이 아니어서 재요청되는 경우가 있다. 도입과 정리 장면은 마커 위반이면 단순화된 장면으로 대체된다. 낱말 점검은 글자가 있는지만 보므로 뜻을 뒤집은 문장은 사람이 발췌와 비교해야 한다. 설명형에는 섹션 이름 표시가 없다(섹션 구분 장면 없이 진행).
- **흐름 A 설명형**: 작은 소제목("01 · 정의")이 제목으로 잡혀 fanout 가운데 상자에 나온다(⑤ 제목 고르기). 한도에 안 맞는 슬라이드는 classic으로 남아 흰 화면 사이에 낀다.
- **PPT 내보내기**: 다시 올리면 템플릿이 일부 바뀐다(callout은 lines, flow와 fanout이 서로 바뀜). 표 슬라이드는 다시 올리면 건너뛴다. 맑은 고딕에서의 실제 모양은 PowerPoint로 직접 확인 필요(서버에 글꼴 없음). LibreOffice 그림에서는 한글과 숫자 사이에 빈칸이 보인다.
- 표와 도형이 많은 PPT 슬라이드는 영상에서 빠진다(`slide_image` 미구현, ⑤).
- 대본: 길이 흔들림, 띄어쓰기 누락, 기존 템플릿 프롬프트에는 마커 단어 누락 방지 규칙이 없다(⑥).
- 어두운 섹션 화면과 흰 설명형 화면 사이는 컷.
- **웹**: 인증 없음. 설명형 스타일 선택 없음. 문서로 만들기는 항상 mock이고 진짜 실행 장치(관리자 키)가 없다. 갤러리는 보기만 되고 **다시 열어 고치기 없음**. 목차는 보고 승인만 되고 직접 고치기 없음(서버에는 `outline_md apply`가 있음). 같은 이름 작업 구분이 어려움. 화면의 기업 로고(`src/assets/lgcns-logo.png`)는 밖에 공개하기 전에 확인이 필요하다.
- **자막**: 흐름 B에 옵션이 없고 웹에서 켤 수 없다.
- **사람 검토 단계**: 대본을 음성 전에 확인하는 단계가 없다(지금은 끝까지 자동). 점검 보고서와 회귀 세트는 아직 없다(개발용 점검으로 분리).

## 팀 역할 (7개 영역)

| # | 영역 | 담당 | 비고 |
|---|------|------|------|
| ① | 웹 화면 꾸미기 | 이윤서 | 업로드 화면 디자인, 문서로 만들기 화면(PR #56)은 들어감. 다음: 스타일 선택, 목차 편집 화면(담당 미정) |
| ② | 영상 템플릿 + 텍스트로 PPT 만들기 | **이선호(조장)** | 설명형, 흐름 B, 목소리 정리 완료. 다음: 웹 진짜 실행 장치, 스타일 선택 |
| ③ | 수정 기능 | 임채진, 이찬민 | **"대본 확인·수정" 하나의 기능**: 음성 만들기 전 검토와 영상 후 수정을 같은 화면과 서버 기능으로. 장면 대본 수정 → 규칙 검사 → 그 장면만 음성과 화면 다시 → 강의 재조립. 갤러리에서 예전 작업 다시 열기, 보관 정책 |
| ④ | 자막 | 이찬민 | PR #57 완료(PPT로 만들기, 기본 꺼짐). 다음: 흐름 B(`outline_to_video`)에 `--subtitles`, 웹에서 켜기(웹 담당과) |
| ⑤ | PPT 분석 개선 | 정민서, 류한울 | `feature/minseo-ppt-analysis` 진행 중. `slide_image`(표·도형 슬라이드), 글자 크기로 진짜 제목 고르기(설명형 fanout 문제와 연결) |
| ⑥ | 대본 품질 | 이은석 | **말투를 기업 교육용으로 통일, 장면 사이 연결**(앞뒤 장면을 알려 주기). 50자 규칙은 유지. 띄어쓰기, 길이, 기존 템플릿 마커 규칙, 발음 사전 늘리기. `script.md` 끝의 설명형 섹션(explain_, 쉼표 규칙, guide:preview, guide:recap)은 그대로 둘 것 |
| ⑦ | 점검 보고서와 회귀 세트 | 조효빈 | 사람이 거치는 단계가 아니라 **"개발용 점검"**(변환 결과 정리, 코드 변경 전후 비교). `check_*_rules.py`를 일반화할 수 있음 |

겹치는 파일: `Scene.tsx`, `types.ts`, `templates.py`(②④⑤), `lecture.py`(③④, 자막 반영됨), `script.md`와 `script_gen.py`(②⑥), `src/`(①③⑦).

## 다음 할 일

**② 조장**
1. [x] 목소리 다듬기
2. [x] 웹에 흐름 B 연결(PR #56, 웹 담당이 구현). 남은 것: 설명형 스타일 선택, **문서로 만들기에도 진짜 실행 장치(`WEB_ALLOW_REAL`, 관리자 키)** 붙이기
3. [ ] **수정 기능 범위 전달(③)**: 영상 후 수정과 음성 전 대본 검토를 "대본 확인·수정" 하나로 만들 것, PPT와 문서로 만든 영상 모두 대상, 갤러리에서 다시 열기
4. [ ] **목차 편집 화면 담당 정하기**(웹 화면이 목차 보기·승인만 됨. 서버 `outline_md apply`가 있어 화면에 편집 칸만 붙이면 됨)
5. [ ] 팀원 PR 확인과 Merge: 민서(PPT 분석), 은석(`feature/script-gen-eval-test`, 대본 말투). 대본 말투는 진짜 대본 전후 비교를 돌려 준다
6. [ ] 설명형 화면에 작은 섹션 이름 표시(렌더러), 흐름 B를 한 명령으로 묶기(선택)
7. [ ] AI 이미지 넣기(OpenRouter 크레딧, 선택)

**팀원 연결**: 자막 담당은 흐름 B에 `--subtitles` 붙이기, 웹 담당과 자막 켜기 화면 협의.

**코드 외**: Udemy 요건, ElevenLabs 약관, Remotion 라이선스, Starter 자동 결제 날짜 확인, 맑은 고딕 PPT를 PowerPoint로 열어 확인, 화면의 기업 로고 사용 확인. 노션 영역별 페이지(10/21 작성)는 낡아서 갱신 필요(자막은 완료, 수정 기능과 대본 규칙 변경 반영).

## 결정된 사항

| 날짜 | 결정 | 이유 |
|------|------|------|
| 10/17 | 씬 단위, 강의 4분 상한, 섹션을 쪼개지 않음 | 부분 수정, 챕터 단위 |
| 10/17 | 렌더 검증은 프레임 sha256 비교 | mp4 바이트는 매번 다름 |
| 10/18 | `--allow-length-warning`: 길이만 경고 통과, 마커 위반은 중단 | 한 씬 때문에 전체가 멈추지 않게 |
| 10/21 | 웹은 항상 mock | 비용 사고 방지 |
| 10/23 | 설명형 추가, 기존 8종 유지, 강의 하나에 색 하나(navy) | 그림과 표지 화면은 설명형에 없음 |
| 10/23 | 글 길이 한도 = 가장 작은 단계, 렌더러와 서버는 공용 예시로 같은 결과 확인 | 넘침과 두 구현의 어긋남 방지 |
| 10/23 | 전환은 덱 안 앞뒤가 설명형인지로 | 강의 조립은 다시 렌더하지 않음 |
| 10/23 | 발음은 음성으로 보낼 때만, 자막용 `timing.json` 항상 | 대본과 자막은 원래 글자 유지 |
| 10/23 | `--style` 기본 classic, 설명형은 선택 | 기존 결과 바이트 유지 |
| 10/23 | 자료 조각 id는 파일 내용 해시로 | 다시 읽어도 출처가 안 꼬임 |
| 10/23 | 목차는 사람이 `outline.md`를 고치고 승인, 승인 해시로 바뀐 목차 거절 | 확인한 목차와 쓰는 목차가 같게 |
| 10/23 | 근거 점검: 숫자, 따옴표 낱말, 영어 낱말이 인용 조각에 있는지(공백 무시, "7700번"처럼 번호 접미사는 숫자만) | AI가 지어내는 건 주로 구체적인 값 |
| 10/23 | 흐름 B는 섹션 구분 장면 없이, 도입 장면이 섹션 미리보기 | 옆으로 이어지는 전환 유지 |
| 10/24 | PPT는 고칠 수 있는 글상자, 도형, 표로. 아이콘은 하나에 도형 하나. 기본 글꼴 맑은 고딕 | 사람이 고쳐 쓰는 용도, 다시 올려도 건너뛰지 않게 |
| 10/24 | 목소리는 기존 `JBFqnCBsd6RMkjVDRZzb`, 속도 1.0, 안정성 0.7(`.env`) | 한국어 목소리와 낮은 속도(0.77)보다 자연스러움. 속도 0.7 근처는 문서상 품질 저하 |
| 10/24 | 문장 사이 쉼은 음성 편집이 아니라 대본으로(쉼표 없이 30자 넘게 쓰지 않기, 설명형만, 경고만) | 오려 붙인 음성과 완전한 무음은 귀에 부자연스러움 |
| 10/24 | 한국어 발음 사전은 어절 첫머리에서만 바꿈 | 짧은 항목이 다른 낱말 안에서 몰래 바뀌는 것 방지 |
| 10/24 | 테스트는 `.env`와 셸의 설정 값을 읽지 않음 | 누구 컴퓨터에서든 같은 결과 |
| 10/26 | 웹의 문서로 만들기는 목차를 **보고 승인만**, 항상 mock | 비용 사고 방지, 직접 고치기는 다음 |
| 10/27 | 자막은 기본 꺼짐, 원래 글자(`timing.json`)로 만들어 발음 사전의 영향이 없음 | 기존 영상 불변, 자막과 음성 글자 분리 |
| 10/27 | **수정 기능과 음성 전 대본 검토를 "대본 확인·수정" 하나로** 만든다 | 서버가 하는 일이 같음(대본 수정 → 규칙 검사 → 그 장면부터 다시 → 재조립) |
| 10/27 | 점검 보고서 검토를 사람 단계에서 빼고, 점검 보고서와 회귀 세트는 "개발용 점검"으로 분리 | PPT 흐름은 PPT 자체가 목차라 별도 검토가 필요 없음 |
| 10/27 | 대본 말투는 기업 교육용으로 통일, `script.md` 기존 문구 수정을 이번에만 허용 | 숏츠 같은 비격식체가 섞여 전문성이 떨어짐 |

## 팀 협업 규칙

1. **main에서 작업하지 않는다.** `git checkout main`, `git pull`, 새 브랜치 `feature/이름-내용`.
2. 의존성이 바뀌면 `cd server && .venv/bin/pip install -e '.[dev]'`, `cd renderer && pnpm install`, 루트 `npm install`.
3. 작업 중 main이 바뀌면 `git fetch origin` 후 `git merge origin/main`. **force push 금지.**
4. **commit 전 `git status`, `git add .` 금지(경로 지정), 저장소 루트에서.** VS Code의 파란 Commit 버튼은 누르지 않는다.
5. PR은 올리고 Merge는 조장. Merge 후 `git checkout main`, `git pull`, `git branch -d`.
6. **Claude Code**: PR 하나마다 새 대화, "계획부터", 보호 테스트(골든, 프롬프트 해시 30개, `test_three_item_compat`, `test_templates`, `test_cues`, `test_pptx_parse`, 렌더러 프레임 해시)가 깨지면 멈추고 보고. 보고의 숫자는 직접 확인.
7. 렌더러를 고칠 때는 편집 전에 기준 프레임 해시를 저장.
8. `script.md`는 기존 섹션을 바꾸지 않고 끝에 새 섹션만 추가.
9. 렌더하는 작업은 공용 서버 사용 규칙을 요청문에 넣는다.
10. 진짜 호출은 커밋 전에 한 번 돌려 본다. 실제로 돌려야만 나오는 문제가 있다(10/23 도입 장면 마커 부족).
11. **Handoff.md는 조장만 수정한다.**
12. **팀원 PR을 합치기 전**: GitHub의 Files changed에서 보호 영역(`prompts`, `core`, `providers`, `.env`, `tmp/`)이 안 바뀌었는지 보고, 서버에서 그 브랜치로 `pytest`와 필요한 웹 검사(`npm test`, `lint`, `build`)를 돌린 뒤 `main`으로 돌아온다. 확인한 커밋 번호가 PR의 마지막 커밋과 같은지 본 뒤 Merge.

---

## 작업 로그

### 2026-10-26 ~ 10-27
- 웹: 문서로 만들기 화면과 서버 API, 갤러리, 업로드 화면 디자인(PR #56) 확인과 Merge
- 자막: 자막 파일과 화면 자막(PR #57) 확인(진짜 목소리로 싱크 확인)과 Merge
- 구조 그림 Workflow v0.4와 Workflow.md 갱신. 수정 기능과 대본 검토를 하나로, 점검 보고서는 개발용 점검으로
- 대본 말투 개선 요청 접수(은석), 브랜치로 진행

### 2026-10-23 ~ 10-24
- 흐름 A에 설명형 스타일(`--style explainer`), 아이콘 자동 선택
- 흐름 B: 참고 자료 읽기, 목차와 사람 승인, 목차로 장면과 영상, PPT 내보내기
- 흐름 B 진짜 실행으로 회사 규칙 8/8, 첫 실행의 도입 장면 실패를 찾아 고침
- ElevenLabs Starter 가입, 목소리 피드백 수집
- 목소리 설정 도구와 비교 도구, 쉼 실험(제외), 대본 쉼표 규칙, 테스트 `.env` 격리, 한국어 발음 사전. 최종 목소리 결정

### 2026-10-22 ~ 10-23
- 역할 7개 영역, 노션 가이드. 설명형 렌더러 5종, 아이콘 226개, 전환. 서버 등록, 발음 사전, 렌더 설정. 공용 서버 부하 사고와 규칙

### 2026-10-17 ~ 10-21
- 파이프라인 뼈대, 기존 템플릿 8종, 진짜 대본과 음성 연결, `deck_to_video`, 웹, 팀 덱 실제 시험