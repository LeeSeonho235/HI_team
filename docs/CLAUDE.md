# CLAUDE.md — Claude Code 작업 지침

> v0.3 · 이 저장소에서 작업하는 AI 코딩 에이전트(Claude Code)와 팀원이 **매 세션 시작 시 먼저 읽는 문서**.

## 프로젝트 한 줄

**PPT를 넣으면** 한 화면 안에서 점검 → 대본 → 음성 → 영상까지 만들고, 단계마다 검토·수정할 수 있는 교육 영상 플랫폼. 결과물은 **3~4분 강의 시리즈**. **PPT가 엉성해도 영상은 잘 나오는 것**이 차별점. 최종 목표는 팀 전공 주제 강의로 **기업 방식보다 나은 품질을 블라인드 테스트로 증명**하고 **Udemy에 업로드**. (과제 06, 8팀)

용어
- **원본 슬라이드(source slide)**: 업로드한 PPT의 한 장
- **씬(scene)**: 처리 단위. 원본 슬라이드 1장 → 씬 1개 이상(글 많으면 분할)
- **강의(lecture)**: 씬 묶음, 3~4분 MP4 1개
- **모드**: `redesign`(내용만 꺼내 우리 템플릿으로) / `original`(원본 이미지 + 확대·스포트라이트)
- **큐(cue)**: 대본 속 `{{e1}}` 마커 → 그 말을 할 때 화면 요소 e1을 강조

## 먼저 읽을 문서

| 문서 | 언제 |
|------|------|
| `docs/Handoff.md` | **세션 시작 시 필수** — 현재 상태, 다음 할 일 |
| `docs/PRD.md` | 기능 ID(F·Q·P·X), 우선순위, 품질 차별점(6장) |
| `docs/Architecture.md` | 파이프라인, ANALYZE 규칙, 큐 시스템, 데이터 모델, Remotion·FFmpeg |
| `docs/Wireframe.md` | 화면(S1~S7) 구현 시 |
| `docs/Interview.md` | 요구사항 근거 |
| `docs/Benchmarking.md` | 기술 선택 이유, 블라인드 테스트 계획 |

## 기술 스택

- Frontend: Next.js + TypeScript + Tailwind + `@remotion/player` — `apps/web`
- Renderer: **Remotion** (Node) — `renderer/`
- Backend: FastAPI + SQLAlchemy + Pydantic v2 — `server/`
- Queue: Redis + RQ — `server/worker.py`
- DB: PostgreSQL (테스트 SQLite)
- Import: python-pptx, LibreOffice headless, pdftoppm, pdfplumber
- Media: FFmpeg (조립, ducking, loudnorm, 자르기)
- AI: Claude API (텍스트 + 비전), ElevenLabs (TTS, 문자 타임스탬프) — `server/providers/` 뒤에

## 명령어

```bash
docker compose up -d postgres redis
cd server && uv run uvicorn api.main:app --reload
cd server && uv run rq worker pipeline
cd renderer && pnpm dev                          # Remotion Studio (템플릿 개발)
cd renderer && pnpm render --props ../tmp/scene.json --out ../tmp/clip.mp4
cd apps/web && pnpm dev
cd server && uv run pytest                       # 항상 Mock
uv run python -m pipeline.cli run samples/bad_deck.pptx --mock   # E2E 무료
uv run python -m pipeline.cli run samples/bad_deck.pptx --real   # 실제 API (비용)
```
> 실제와 다르면 이 문서를 고친다.

## 반드시 지킬 규칙

1. **비용**: 실제 외부 API 호출은 명시적 요청 시에만. 기본 `PROVIDER_MODE=mock`. 테스트에서 실제 API 금지. `MockTTS`는 글자수 기반 가짜 타임스탬프를 만들어 큐 시스템까지 무료로 테스트한다.
2. **씬 단위**: 대본·음성·클립은 항상 씬 단위로 만들고 저장. 전체를 한 번에 처리하는 코드 금지.
3. **화면 = 데이터 + 템플릿**: 화면은 `scene.content` JSON과 Remotion 템플릿으로만 결정된다. 렌더 결과가 실행마다 달라지는 요소(랜덤, 현재 시각 등) 금지.
4. **캐싱**: TTS 호출 전 `script_hash` 확인. 해시는 **큐 마커를 제거한 정규화 텍스트** 기준 (마커만 바뀌면 TTS 재호출 없이 cue만 재계산).
5. **LLM 출력**: Pydantic 스키마 검증, 실패 시 1회 재요청 후 에러 상태.
6. **프롬프트**: `server/prompts/*.md`에 둔다. 코드에 하드코딩 금지.
7. **자동 조치는 되돌릴 수 있게**: ANALYZE가 한 조치(키워드화, 분할, 업스케일, 모드 지정)는 `ISSUE`로 기록하고 사용자가 override 가능해야 한다. **오타는 제안만, 자동 수정 금지.**
8. **원본 내용 보존**: 다시 디자인할 때 사실·숫자·용어를 바꾸지 않는다. 키워드는 원문에서 뽑고, 원문에 없는 내용을 화면에 추가하지 않는다.
9. **강의 조립은 재렌더링 없이**: 자르기·경계 이동은 클립 재조립만. 씬 중간 자르기만 그 씬 재렌더.
10. **배경음악은 강의 조립 단계에서** 넣는다 (씬 경계에서 끊기지 않게). 효과음은 씬 클립 안.
11. **에셋 라이선스**: BGM·효과음·아이콘·폰트는 상업 이용 가능한 것만, `assets/LICENSES.md`에 출처 기록.
12. **API 키**: `.env`에만. 프론트로 보내지 않는다. `.env` 커밋 금지.
13. **외부 API 스펙**: 기억으로 쓰지 말고 공식 문서 확인 → `Architecture.md` 11장에 날짜와 기록.
14. **커밋**: 기능 ID 포함 (`feat(Q1): cue mapping from char timestamps`).
15. **세션 종료 전** `docs/Handoff.md` 갱신.

## 브랜치·커밋 규칙

- **main 은 직접 고치지 않는다.** 커밋·push·병합 모두. 병합은 사람이 리뷰한 뒤 직접 한다.
- 브랜치 이름: `종류/이름-설명` (영어 소문자, 단어 사이 `-`). 종류는 `feat` / `fix` / `docs` / `chore`. 예: `fix/seonho-video-lag`
- 브랜치는 최신 main 에서 새로 만든다 (`git fetch` 뒤 `origin/main` 기준). 브랜치 하나에 고칠 거리 하나만.
- 앞 PR 위에 쌓아야 할 때만 그 브랜치에서 만들고, PR 도 `--base <앞 브랜치>` 로 연다. 본문에 "#N 다음에 병합"을 적고, 앞 PR 이 병합되면 base 를 main 으로 바꾼다.
- 커밋 메시지: 위 14번처럼 기능 ID 를 넣는다 (`fix(P1): ...`). 기능 ID 가 없으면 `종류: 설명` (`chore: PR 템플릿 추가`). 커밋 하나에 의미 하나.
- `git add` 는 바꾼 파일 이름을 직접 적는다 (`git add .`, `git add -A` 금지). 커밋 전에 `git status` 와 `git diff --staged` 로 확인하고, `tmp/`, `storage/`, `.env`, 영상 파일이 들어가 있으면 멈춘다.
- 새 프론트 테스트 파일을 만들면 `package.json` 의 `"test"` 목록에도 넣는다 (없으면 실행되지 않는다). 되도록 기존 테스트 파일에 이어서 쓴다.
- 작업 폴더: `~/Team-project` 는 main 고정(공개 서비스가 이 폴더의 코드·`dist/`로 돈다), 작업은 `~/Team-project-dev` 에서 `git switch -c <브랜치> origin/main`. `npm run build` 금지(빌드 확인은 `npx vite build --outDir <임시 폴더>`), 공개 `dist/` 빌드와 API 재시작은 사람이 병합 뒤에 한다.
- PR 본문은 `.github/pull_request_template.md` 항목(무엇을 / 왜 / 어떻게 확인했나 / 화면 변화 / 확인 못 한 것 / 앞 PR)대로 쓴다.

## 대본 기준

- 말투: 도입·마무리는 합니다체("~합니다"), 본론은 해요체("~예요", "~해요"). 한 장면 안에서는 섞지 않는다. "~거든요", "~죠?", "~네요" 같은 맞장구 말투는 쓰지 않는다
- 순서 표현은 "먼저, 이어서, 마지막으로"만 쓴다 ("첫째", "1번", "첫 번째" 금지)
- **한 문장 50자 이내** (프롬프트에는 여유로 45자 이하를 안내함)
- 원문에 없는 평가·효과·인과("그래서")·순위("가장")는 덧붙이지 않는다
- **화면에는 키워드, 자세한 설명은 대본으로** — 화면 글을 그대로 읽지 않는다
- 화면 요소를 언급하는 구절 앞에 `{{요소id}}` 마커. 마커 바로 뒤에 그 항목의 핵심어를 직접 말하고, 조사로 시작하거나 마커만 두면 안 된다
- 강의는 도입 씬(훅), 본론 씬(다음 장면을 예고하지 않음), 마무리 씬(요약과 짧은 마무리, 다음 강의·후속 일정 예고는 하지 않음)으로 나뉜다
- 화면 종류별 규칙은 `server/prompts/script.md`가 기준
- 발표자 노트가 있으면 우선 반영
- 한국어 분당 약 300~350자로 시작, 실측으로 보정
- 영어 약어·숫자는 발음 사전으로 정규화 후 TTS

## 다시 디자인 테마 기본값

- 16:9, 1920×1080, 흰 배경 + 버건디 포인트
- 표지·섹션·요약: 배치 버전 1~3 은 어두운 배경. **배치 버전 4(v4)는 밝은 배경**이고, 강조는 강조색 카드로 한다 (넓은 면 그라데이션·blur 광원 없이)
- 상단 라벨 `SECTION n · 이름`
- 폰트 Pretendard (renderer에 로컬 포함), 본문 최소 28px (1080p 기준)
- 한 화면 키워드 최대 5개, 키워드당 기본 15자 이내 (템플릿·위치별 한도는 `Architecture.md` 11-4 표: `big_statement` 40자, `definition` 용어 15·정의 45자, `checklist` 항목 24자)

## 하지 말 것

- 생성형 영상 모델을 핵심 렌더링에 쓰지 않는다 (결과가 매번 달라 부분 수정과 충돌)
- 영상 편집기를 처음부터 만들지 않는다 → Remotion + FFmpeg 조합
- 품질 차별화(Q1~Q7)를 E2E(F1~F7, 원본 모드) 완성 전에 시작하지 않는다
- 아바타 관련 작업은 이번 범위 밖
