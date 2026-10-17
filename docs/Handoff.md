# Handoff.md — 작업 인수인계 / 현재 상태

> v0.5 · 2026-10-17. 세션이 끝날 때마다 **"현재 상태"와 "다음 할 일"을 갱신**한다.
> 이 파일은 팀 전원이 건드려서 충돌이 가장 많이 난다. 고치기 전에 `git pull`, 고친 뒤엔 바로 올린다.

---

## 현재 상태 (2026-10-17)

**PPTX 한 개 → (슬라이드 분석) → Claude 대본 → ElevenLabs 음성 → 말하는 순간 항목이 강조되는 강의 영상**의 각 단계가 모두 동작한다. 단계를 한 줄로 잇는 명령(`deck_to_video`)과 웹 화면은 아직 없다.

- 테스트: pytest 435개 통과 (`cd server && .venv/bin/pytest -v`). 테스트는 실제 API를 부르지 않는다.
- 진짜 부품으로 끝까지 돈 것: Claude 대본 3씬 → 진짜 음성 → 강의 1개(84초, 경고 0).
- **웹 화면은 없다.** `server/api/main.py`는 라우트가 없는 빈 앱이다. 저장소 루트의 `src/`, `index.html`, `vite.config.js`는 초기에 만든 Vite 프로토타입이고 이 파이프라인과 연결돼 있지 않다.

### 만들어진 것

| 단계 | 파일 | 한 줄 설명 |
|------|------|-----------|
| 서버 뼈대 | `server/core/`, `server/api/main.py` | DB 모델 7개, 설정. API 라우트 없음 |
| Provider | `server/providers/` | LLM·TTS 인터페이스 + Mock + 실제(Claude, ElevenLabs) |
| PPTX 가져오기 | `server/media/pptx_parse.py`, `pipeline/import_.py` | 글자·표·이미지·노트·글자 크기를 `slides.json`으로 |
| 슬라이드 → 씬 | `pipeline/slides_to_scenes.py` | 규칙 기반. LLM은 후보 **번호만** 고름 |
| 대본 생성 | `pipeline/script_gen.py`, `prompts/script.md` | 키워드 3개 + 설명 → 마커 `{{e1}}{{e2}}{{e3}}` 포함 대본 |
| 큐 계산 | `server/media/cues.py` | 마커 위치 × 음성 글자별 시각 = 강조 시각 |
| 씬 렌더 | `pipeline/scene.py`, `renderer/` | Remotion, `title_bullets` 템플릿 1개 |
| 강의 조립 | `pipeline/lecture.py` | 섹션 우선, 상한 4분, 씬 중간에서 안 자름, 렌더 캐시 |

### 실행 방법 (저장소 루트에서, 기본은 전부 mock = 무료)

```bash
P=server/.venv/bin/python
$P -m pipeline.import_ samples/bad_deck.pptx --out tmp/import
$P -m pipeline.slides_to_scenes tmp/import/slides.json --out tmp/scenes_in --llm mock
$P -m pipeline.script_gen tmp/scenes_in/scenes_input.json --out tmp/script --llm mock
$P -m pipeline.lecture tmp/script/scenes.json --out tmp/lecture
```

- 진짜 대본: `script_gen ... --llm real --max-scenes N` (Claude API 비용)
- 진짜 음성: `lecture ... --tts real --voice JBFqnCBsd6RMkjVDRZzb` (ElevenLabs 크레딧)
- 같은 입력은 캐시를 써서 두 번째부터 비용이 들지 않는다. 캐시를 쓰는 검증만 하려면 `script_gen --replay`.
- `--tts real`은 `--voice`가 필수. 샘플의 `voice_id: mock`으로는 호출 전에 막힌다.

## 비용과 키 규칙

| 항목 | 상태 |
|------|------|
| ElevenLabs | 무료 플랜 월 10,000크레딧, 1글자 = 1크레딧. 사용 1,148 / 남은 8,852 (10/17 기준) |
| Claude API | 선불 5달러 충전, 사용 약 $0.01 미만. 기본 모델 `claude-haiku-5-5` (Opus·Fable·미등록 모델은 코드가 막음) |
| 글자당 음성 시간 | 진짜 음성 약 0.135초, mock 0.18초 (4분 ≈ 1,700자) |

1. **키는 서버 루트 `.env`에만 둔다.** 터미널 `read -rs`로 입력하고, 채팅·메모장·스크린샷·Claude Code 대화에 붙이지 않는다.
2. **키 관리자는 한 명.** 실제 호출(`--llm real`, `--tts real`)은 그 사람이 한다. 팀원은 mock으로 개발한다.
3. 키가 화면이나 채팅에 한 번이라도 노출되면 **폐기하고 새로 발급**한다 (10/17에 한 번 있었고 폐기·재발급함).
4. 진짜 호출 전에 씬 1개로 먼저 시험하고, Console 잔액과 크레딧을 확인한다. 자동 충전은 끈다.
5. 개발·테스트는 mock, 진짜 호출은 확인용과 최종 영상에만.

## 막힌 것 / 확인 필요

| 항목 | 상태 | 영향 |
|------|------|------|
| 서버 패키지 설치 (libreoffice, poppler-utils, fontconfig, 한글 폰트) | 관리자에게 요청 필요 | PPT → PNG 변환 불가 (원본 모드·미리보기) |
| 웹 화면 방향 | 미정 (Next.js vs 기존 Vite) | 웹 시작 전에 팀 결정 필요 |
| Remotion 라이선스 | 학생 팀 범주·가격 미확인 (FAQ 확인 필요) | 직원 4명 이상 영리 기업이 쓰면 유료일 수 있음 → 기업에 고지 |
| 기업 답변 | 아바타 없이 괜찮은지, Udemy 계정, 부분 수정 단위 | |
| 실제 PPT 시험 | 샘플은 AI가 만든 것 | 건너뛰기 기준·키워드 품질 검증 필요 |
| ElevenLabs 상업 이용 | 무료 플랜 조건 미확인 | Udemy 업로드 전 요금제 확인 |

### 알려진 한계 (코드가 못 잡는 것)

- 대본의 **새 사실 추가 여부**, **마커가 키워드를 처음 말하는 구절 앞인지**는 프롬프트에만 의존 → 사람이 검토해야 한다.
- 모델이 단어 사이 공백을 빠뜨리는 경우가 있다 (예: "통하려면프로토콜") → 자막 단계에서 공백 정리 필요.
- 문단형 슬라이드의 키워드는 규칙만으로는 문장 조각이 된다. LLM 번호 고르기는 가짜 provider로만 시험했다.
- section = 슬라이드 제목이라 제목이 모두 다른 PPT는 강의가 잘게 쪼개질 수 있다.
- 건너뛰기 기준(`empty_shape` 10 이상)은 샘플 두 개에 맞춘 값이다.
- bad_deck은 `script_gen` mock이 마지막 씬에서 문장 50자 초과로 실패한다 (mock 템플릿 한계, 진짜 LLM에는 해당 안 됨).

## 다음 할 일

**코드**
1. [ ] `deck_to_video`: PPTX 하나 → 강의 영상을 한 줄로 (단계 사이 비용 요약과 확인)
2. [ ] 실제 PPT 2~3개로 `slides_to_scenes` 시험, 기준값 조정
3. [ ] 웹 화면 방향 결정 → API 라우트 + 작업 상태 + 업로드·재생 화면
4. [ ] 템플릿 추가 (`steps`, `cards`, `table`)
5. [ ] 부분 수정, 자르기 (씬 경계 시각은 `lectures.json`에 이미 있음)
6. [ ] 자막(공백 정리 포함), 배경음악
7. [ ] 서버 설치 후: PPT → PNG 변환

**코드 외**
8. [ ] 서버 관리자 찾아 설치 요청
9. [ ] 기업에 후속 질문: 아바타 없이 괜찮은지, Udemy 계정, 부분 수정 단위, Remotion 라이선스 고지
10. [ ] 블라인드 테스트용 실제 PPT 2개, Udemy 요건 조사
11. [ ] ElevenLabs 요금제(상업 이용·월 한도) 확인

## 결정된 사항

| 날짜 | 결정 | 이유 |
|------|------|------|
| 10/17 | 씬 단위 파이프라인, 씬 → 강의(≤4분) | 부분 수정·분할 요구 |
| 10/17 | 4분은 상한이지 목표가 아니다 (짧으면 짧게) | 억지로 늘리지 않음 |
| 10/17 | 섹션을 쪼개지 않는 강의 묶기 | 챕터 단위로 끊겨야 이어 보기 쉬움 |
| 10/17 | 분량은 글자 수가 아니라 **문장 수**로 지시 | 모델이 글자 수를 못 셈 (목표 80/160/230 → 206/239/351자) |
| 10/17 | 문장당 평균 40자, role별 최소 문장 intro 4 / body 3 / outro 5 | 관측 평균 35.5자 |
| 10/17 | 문장 수·15자 미만 문장은 soft(기록만) | 좋은 대본을 거절하지 않음 |
| 10/17 | LLM은 문장을 쓰지 않고 후보 **번호만** 고름 (슬라이드 → 씬) | 원문에 없는 말이 섞일 수 없게 |
| 10/17 | 잘림·400은 재호출하지 않고 중단 | 비용 보호 |
| 10/17 | thinking: Haiku `disabled`, Sonnet `between_tools`, 끌 수 없는 모델은 호출 금지 | 대본 생성은 추론 불필요 |
| 10/17 | 렌더 검증은 프레임 PNG sha256 비교 | mp4 바이트는 매번 다름 |
| 10/17 | 서버 `uv` 없음 → venv + pip, ffprobe는 `npx remotion ffprobe` | 설치 권한 없음 |
| 10/17 | 아바타 제외(추후), 생성형 영상 모델은 핵심에서 제외 | 범위·결과 일관성 |

## 팀 협업 규칙

1. **브랜치**: `feature/이름-내용` (영어 소문자, 하이픈). 한 브랜치 = 한 가지 작업, PR로 main에 합치고 `git branch -d`.
2. **작업 시작 전 `git pull`.** 팀원 컴퓨터는 자동으로 안 바뀐다. 안 보이면 `git branch`로 main인지 확인.
3. main 최신을 내 브랜치로: `git fetch origin` 후 `git merge origin/main` (`origin/`을 빼면 옛 main과 합쳐 "Already up to date").
4. **force push 금지.**
5. **commit 전에 `git status`로 올라갈 파일 확인.** `.env`, `.venv`, `node_modules`, `tmp/`, `*.egg-info`가 있으면 안 됨. `git add .` 대신 경로 지정.
6. pull 인증 오류: VS Code `Developer: Reload Window` 또는 터미널 `Relaunch Terminal`.
7. **Claude Code에 시킬 때**: 한 요청에 한 덩어리, 완료 기준과 함께. "계획부터 보여줘". 끝나면 `pytest`, `git status`, `git diff --stat`로 직접 확인. 실제 호출(`--llm real`, `--tts real`)은 사람이 직접 실행.
8. Handoff.md는 한 번에 한 사람이 고친다.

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

### 2026-10-17 (하루 요약)
- 서버 뼈대, PPTX 가져오기, Remotion 렌더러, 강조 큐(렌더·계산), 씬 파이프라인
- ElevenLabs 연결, `--tts real --voice`, 강의 조립
- Claude API 연결, 대본 생성기(문장 수 기반 분량 지시), 슬라이드 → 씬 변환
- 문서 v0.1 ~ v0.5, 샘플 PPT 2개(good/bad), 협업 규칙 정리
