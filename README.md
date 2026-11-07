# 교육 영상 스튜디오 (8팀 · 과제 06)

PPT, 또는 **주제 + 참고 문서**를 올리면 **소리와 자막이 있는 설명형 강의 영상**이 나오고, 문서로 만든 경우에는 **고칠 수 있는 PPT**도 함께 나옵니다.

> 이 문서는 코드와 `docs/`로 확인한 내용만 적었습니다. 확인하지 못한 것은 **(확인 필요)** 로 표시했습니다. 현재 상태의 기준은 [docs/Handoff.md](docs/Handoff.md)(v1.6, 2026-11-05)입니다.

## 목차

1. [주요 기능](#주요-기능) · 2. [만드는 흐름](#만드는-흐름) · 3. [기술 스택과 폴더](#기술-스택과-폴더) · 4. [빠른 시작](#빠른-시작) · 5. [환경변수](#환경변수) · 6. [비용과 안전장치](#비용과-안전장치) · 7. [알려진 한계](#알려진-한계) · 8. [팀과 역할](#팀과-역할) · 9. [법적 확인 필요](#법적-확인-필요) · 10. [스크린샷](#스크린샷) · 11. [요구사항 진행 현황](#요구사항-진행-현황)

## 주요 기능

- **입구 두 개**: PPT 올리기 / 주제 + 문서(TXT·MD·PDF·PPTX) 올리기
- **목차 확인과 수정** (문서 흐름): 출처가 표시된 목차를 보고, 고치고, 승인해야 다음 단계로 갑니다.
- **소리 있는 영상**(서버의 자동 진짜 실행 모드)과 **소리 없는 미리보기**(mock, 기본값)
- **자막**: 화면에 새겨 넣기(burn), 크기·위치 조절(PR #97)
- **대본 수정**: 영상을 만든 뒤 장면별로 대본을 고칩니다. 진짜 음성은 **고친 장면만** 다시 만듭니다.
- **갤러리(마이페이지)와 다운로드**, **발음 사전**(영상별 / 계정 전체)
- **로그인**: Supabase 이메일 + 비밀번호 (`AUTH_REQUIRED`로 켬, 기본 꺼짐)
- **설명형 템플릿 6종**: `lines`, `fanout`, `table`, `flow`, `callout`, `contrast` + 테마(버건디·틸·네이비·오렌지) + Lucide 아이콘 271개

## 만드는 흐름

기준: [docs/Workflow.md](docs/Workflow.md) (Architecture.md의 전체 구성도는 Next.js·Redis 기준이라 현재 구현과 다릅니다 — 확인 필요).

```mermaid
flowchart TD
  A1[PPT 업로드] --> A2[가져오기<br/>python-pptx] --> A3[슬라이드 분석<br/>규칙 기반]
  B1[주제 + 참고 문서] --> B2[자료 읽기] --> B3[목차 만들기<br/>Claude] --> B4{목차 확인·승인<br/>사람}
  B4 --> B5[장면 구성<br/>Claude]
  A3 --> S[(scenes.json<br/>장면 정보)]
  B5 --> S
  S --> C1[대본<br/>Claude] --> C3[음성<br/>ElevenLabs] --> C4[씬 렌더<br/>Remotion] --> C5[강의 조립<br/>FFmpeg]
  C5 --> C6[완성 확인] --> C7[내보내기<br/>MP4 · 자막 · PPT]
  C6 -. 대본 수정 .-> E[고친 장면만<br/>음성·렌더 다시] -.-> C5
```

mock 모드에서는 Claude·ElevenLabs 자리를 가짜 응답이 대신합니다.

## 기술 스택과 폴더

Python 3.12 · FastAPI · SQLAlchemy · pydantic-settings · python-pptx · pdfplumber / React 19 + Vite / Remotion 4 (Node) / FFmpeg / Claude API · ElevenLabs / Supabase(로그인만).

| 폴더 | 설명 |
|------|------|
| `server/` | FastAPI 서버(`api/`), 파이프라인(`pipeline/`), 프롬프트(`prompts/`), 외부 서비스 연결(`providers/`), 테스트(`tests/`) |
| `renderer/` | Remotion 템플릿과 테마, 아이콘, 자막 렌더 |
| `src/` | 웹 화면(React) |
| `docs/` | 설계·인수인계 문서 (Handoff, Workflow, Architecture, scene_edit 등) |

## 빠른 시작

기본은 **mock이라 비용이 들지 않습니다.** (`PROVIDER_MODE=mock`, 웹 API도 별도 설정이 없으면 항상 mock)

```bash
# 최초 1회 (저장소 루트)
cp .env.example .env                           # .env는 커밋 금지
npm install
(cd server && python -m venv .venv && .venv/bin/pip install -e '.[dev]')
(cd renderer && pnpm install)

# 서버 (터미널 1)
cd server && .venv/bin/python -m api.serve     # 기본 127.0.0.1:8000
# 화면 (터미널 2, 저장소 루트)
npm run dev                                    # 포트 3007

# 테스트 (서버·렌더가 켜진 채 돌리지 않는다)
cd server && .venv/bin/pytest -q               # 실제 API를 부르지 않음
npm test                                       # 화면 로직 단위 테스트
npm run lint
```

`.venv` 생성 방식은 Handoff의 `server/.venv/bin/python` 경로와 pyproject의 의존성에서 추정한 것입니다(확인 필요). CLI로 PPT를 mock 영상으로 만들려면 `server/.venv/bin/python -m pipeline.deck_to_video <pptx> --out tmp/a --style explainer`(Handoff 기준).

## 환경변수

이름과 설명만 적습니다. **값은 `.env`에만 두고 절대 커밋하지 않습니다.**

**공통**

| 이름 | 설명 |
|------|------|
| `PROVIDER_MODE` | `mock`(기본) 또는 `real` (CLI용) |
| `DATABASE_URL` | DB 주소 (기본 SQLite) |
| `API_HOST`, `API_PORT` | 서버 주소와 포트 |
| `CORS_ORIGINS` | 허용 출처(쉼표 구분, `*` 불가) |

**진짜 실행(소리 있는 영상) 필수**

| 이름 | 설명 |
|------|------|
| `ANTHROPIC_API_KEY` | Claude 키 |
| `ELEVENLABS_API_KEY` | ElevenLabs 키 |
| `ELEVENLABS_DEFAULT_VOICE_ID` | 기본 보이스 |
| `WEB_ADMIN_TOKEN` | 관리자 토큰(내부 해시 키 겸용). 없으면 진짜 실행 불가 |
| `WEB_ALLOW_REAL` | 진짜 실행 허용 스위치 |
| `WEB_REAL_AUTO` | 자동 진짜 실행 스위치(기본 꺼짐) |
| `REAL_DAILY_CHARS` | 하루 음성 글자 상한 (코드 기본 6,000) |
| `REAL_DAILY_JOBS` | 하루 진짜 실행 횟수 상한 (코드 기본 15) |

**로그인(선택)**

| 이름 | 설명 |
|------|------|
| `AUTH_REQUIRED` | 로그인 켜기 (기본 꺼짐) |
| `AUTH_OPEN_SIGNUP` | 이메일 인증을 마친 사용자의 가입 허용 (Supabase Confirm email이 켜져 있어야 안전) |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY` | Supabase 주소와 공개 키 |
| `ALLOWED_EMAILS`, `ADMIN_EMAILS` | 허용·관리자 계정 목록(쉼표 구분) |
| `AUTH_URL_SECRET` | 영상·자막·PPT 서명 주소 키 |
| `USER_DAILY_CHARS`, `USER_DAILY_JOBS` | 계정별 하루 한도 (기본 2,000자 / 3회) |

그 밖의 조정값(`ELEVENLABS_STABILITY`, `ELEVENLABS_SPEED`, `RENDER_CONCURRENCY`, `SLIDE_IMAGES`, `MAX_RUNNING_JOBS` 등)은 `server/core/config.py`와 `server/api/settings.py`를 보세요.

## 비용과 안전장치

- 웹 요청에서 `llm`, `tts`, `voice`를 받지 않습니다 (400 `unsupported_param`). 진짜 실행 여부는 서버 설정만 정합니다.
- 한 작업 **씬 12개, ElevenLabs 2,500자** 상한 (요청으로 못 바꿈)
- **하루 한도**: 서버 전체 글자·횟수(`REAL_DAILY_*`), 로그인 시 **계정별** 한도(`USER_DAILY_*`)
- **환불 규칙**: 음성 단계 전에 실패하면 예약을 환불, 음성 단계 뒤 실패나 서버 재시작은 환불하지 않음
- 대본 수정(진짜 음성)은 1회 600자, 작업당 5회
- **키·토큰 유출 금지**: 응답·로그·상태 파일에 나가지 않는지 가짜 키 검색 테스트로 고정 (Handoff 기준)
- 테스트는 `.env`와 실제 API를 쓰지 않습니다.

## 알려진 한계

- **문서 안 표는 영상과 PPT에 `| 기호 |` 그대로** 나옵니다. 자료 맨 앞 안내 문장이 장면 하나가 되기도 합니다.
- **임시 공개 방식**: 무료 터널이라 **주소가 바뀝니다**(재시작·터널 끊김). 서버 재부팅 시 자동 재시작도 안 됩니다.
- **웹 문서 흐름의 목차는 mock**이라(코드 주석: "웹은 mock이라 AI를 부르지 않는다") 문서의 섹션 구조가 줄어들 수 있습니다 **(확인 필요 — 실제 줄어드는 정도는 직접 확인하지 못함)**.
- **한 번에 한 건**: 코드 기본값 `max_running_jobs=1`이고 가득 차면 대기열 없이 `busy`로 거절합니다(`server/api/settings.py`, `jobs.py`).
- **`docs/Architecture.md`는 현재 구현과 다릅니다**(Next.js·Redis·PostgreSQL 기준). 갱신이 필요합니다.
- 설명형 스타일은 웹에서 고정(선택 화면 없음), 갤러리에서 다시 열어 고치는 기능과 PPT 분량 선택은 없음, 발음 사전에 없는 활용형은 어색하게 읽힐 수 있음.

## 팀과 역할

Handoff 역할표 기준입니다.

| 영역 | 담당 |
|------|------|
| 웹 화면 꾸미기 | 이윤서 |
| 영상 템플릿 + 텍스트로 PPT 만들기 (조장) | 이선호 |
| 수정 기능 | 임채진, 이찬민, 류한울 |
| 자막 | 이찬민 |
| PPT 분석 개선 | 정민서, 류한울 |
| 대본 품질 | 이은석 |
| 점검 보고서·회귀 세트 | 조효빈 |

## 법적 확인 필요

**2026-11-06 점검** 결과입니다. 팀이 공개 자료를 읽고 정리한 것이며 **법률 자문이 아닙니다.** 실제 도입 전에 전문가와 약관 원문으로 다시 확인하세요.

- **Remotion**: 점검에 쓴 약관 v5.0은 Remotion 5.0 출시 때 발효 예정인 문서이고, 현재 설치본은 4.0.536이라 **지금은 4.0 약관이 적용됩니다. 4.0 약관의 세부는 확인 필요.** 아래 내용은 라이선스 FAQ 기준입니다: 자동 영상 파이프라인은 Remotion for Automators 대상(렌더 1건당 $0.01, 월 최소 $100)이고, 무료 대상은 개인, 3명 이하 조직, 비영리, 상업 이용 전 평가입니다. 교육기관은 비영리 면제를 받을 수 없습니다. 구매 주체는 코드 소유자입니다. 렌더 집계 방식은 **확인 필요**.
- **FFmpeg**: Remotion 번들은 n7.1이며 `--enable-gpl`, libx264, libx265, libfdk-aac가 포함된 GPL 빌드입니다. 서버에서 렌더하고 영상만 제공하는 현재 방식은 배포 의무가 가볍지만, 코드나 이미지를 전달하면 재배포 이슈가 생깁니다. H.264/AAC 코덱 특허는 사용자 책임입니다.
- **의존성**: 직접 의존성은 모두 MIT/BSD/Apache 계열이고, 글꼴 Pretendard는 OFL, 아이콘 Lucide는 ISC입니다.
- **미해결**: LG CNS 로고 사용 허가, ElevenLabs 상업 이용 플랜 조건(Udemy 업로드 전).
- **외부 API 전송**: 진짜 실행 시 자료와 대본이 Anthropic·ElevenLabs로 전송됩니다. 저작권·기밀 자료는 올리지 않습니다.

## 스크린샷

![갤러리](docs/img/01_gallery.png)
*01 갤러리(둘러보기)*

![대본 수정](docs/img/02_script_edit_player.png)
*02 대본 수정(자막 크기·위치 조절)*

![발음 사전](docs/img/04_pronunciation.png)
*04 발음 사전(낱말과 읽는 법)*

![목차 확인과 수정](docs/img/05_outline_confirm.png)
*05 목차 확인과 수정*

## 요구사항 진행 현황

담당은 Handoff "팀 추가 수정사항과 담당"(11/4) 기준, 상태는 Handoff와 `git log`로 확인된 것만 적었습니다.

| 항목 | 담당 | 상태 |
|------|------|------|
| 로그인 | 이선호 | 완료 (#91, 가입 옵션 #93). 구글 로그인은 미구현 |
| 새로고침·이탈 시 저장 | 이은석 | 확인 필요 |
| 대본 수정 연속 재생과 뒤로가기 | 이윤서 | 확인 필요 |
| 수정 후 재수정 | 류한울 | 확인 필요 |
| 아이콘 리소스 | 조효빈 | 완료 (#98 아이콘 45개 추가, #99 contrast 템플릿) |
| 자막 크기 조절 | 이찬민 | 완료 (#97, 위치 조절 포함) |
| 발음 수정(용어사전) | 정민서 | 완료 (#94, #96. #95는 로그인 시 영상 주소 수정) |
| 영상 뒤로가기 | 임채진 | 확인 필요 |
| 영상 배속 | 임채진 | 확인 필요 |
| 이미지 삽입 | 담당 미기재 | 확인 필요 |
| 화질(해상도) 표시 | 담당 미기재 | 확인 필요 |
