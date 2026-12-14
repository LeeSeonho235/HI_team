# 서버 설치와 운영 (운영 담당자용)

README에 있던 설치·설정 안내를 옮긴 문서입니다. 웹으로 사용만 하는 사람은 [README](../README.md)를 보세요.
회사 서버에 Docker 로 설치해 운영하려면(설치형, 폐쇄망 포함) [Install.md](Install.md)를 보세요.

**필요한 것**: Python 3.12 이상, Node.js, pnpm, FFmpeg

```bash
# 처음 한 번 (저장소 루트에서)
cp .env.example .env                           # .env는 절대 커밋하지 마세요
npm install
(cd server && python -m venv .venv && .venv/bin/pip install -e '.[dev]')
(cd renderer && pnpm install)

# 서버 (터미널 1)
cd server && .venv/bin/python -m api.serve     # http://127.0.0.1:8000
# 웹 화면 (터미널 2, 저장소 루트)
npm run dev                                    # http://localhost:3007
```

기본 설정은 **미리보기 모드(비용 없음, 소리 없는 영상)** 입니다.

## 내레이션 영상 켜기

`.env`에 아래 값을 채웁니다. 값은 `.env`에만 두고 다른 곳에 올리지 마세요.

| 이름 | 설명 |
|------|------|
| `ANTHROPIC_API_KEY` | Claude API 키 |
| `ELEVENLABS_API_KEY` | ElevenLabs API 키 |
| `ELEVENLABS_DEFAULT_VOICE_ID` | 기본 목소리 |
| `WEB_ADMIN_TOKEN` | 관리자 토큰 (없으면 내레이션 영상을 만들 수 없음) |
| `WEB_ALLOW_REAL`, `WEB_REAL_AUTO` | 웹에서 내레이션 영상 허용 / 자동으로 만들기 |
| `WEB_OUTLINE_AI` | 문서 목차·제목 AI. 실제 AI 모드(`WEB_ALLOW_REAL`)에서는 이 값과 상관없이 항상 켜짐. `0` 이면 끔(끄는 용도). 호출이 실패하면 2회 더 시도하고 그래도 안 되면 규칙 목차로 대신하지 않고 오류(`outline_failed`) |
| `WEB_READ_PDF` | 글자 없는 PDF를 AI로 읽기 (기본 켜짐. 자동 만들기가 켜진 서버에서만. 0이면 "읽지 못한 PDF" 안내로 멈춤) |
| `REAL_DAILY_CHARS`, `REAL_DAILY_JOBS` | 서버 전체 하루 한도 (기본 6,000자 / 15회). 0 = 제한 없음 |
| `REAL_DAILY_READ_PAGES` | 서버 전체 하루 AI로 읽는 PDF 쪽 수 (기본 0 = 제한 없음) |
| `REAL_MAX_SCENES`, `REAL_MAX_CHARS` | 영상 하나의 장면 수 / 글자 수 한도 (기본 12 / 2,500). 0 = 제한 없음 |
| `REAL_EDIT_MAX_CHARS`, `REAL_EDIT_MAX_COUNT` | 대본 수정·도우미 적용 한 번의 글자 수 / 영상당 횟수 (기본 600 / 5). 0 = 제한 없음 |
| `SPEAK_MAX_CHARS_PER_JOB` | 영상당 미리 듣기 글자 합계 한도. 0 = 제한 없음 |

## AI 도우미 켜기

| 이름 | 설명 |
|------|------|
| `OPENROUTER_API_KEY` | AI 도우미가 쓰는 키 (`.env`에서만 읽음) |
| `ASSIST_USER_DAILY_CALLS`, `ASSIST_DAILY_CALLS` | 계정별 / 서버 전체 하루 도우미 요청 수 (기본 0 = 제한 없음) |
| `ASSIST_PROMPT_MAX_CHARS` | 요청 한 번의 글자 수 (기본 200) |

## 로그인 켜기 (선택)

| 이름 | 설명 |
|------|------|
| `AUTH_REQUIRED` | 로그인 켜기 (기본 꺼짐) |
| `ENV` | 운영 서버면 `prod` (기본 `dev`). `ENV=prod`(또는 `production`)인데 `AUTH_REQUIRED`가 꺼져 있으면 서버가 시작을 거절합니다 (mock 모드여도 같음) |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY` | Supabase 주소와 공개 키. Google 로그인은 Supabase에서 Google 공급자를 켜면 화면에 버튼이 나옵니다 |
| `ALLOWED_EMAILS`, `ADMIN_EMAILS` | 사용 허가 계정 / 관리자 계정 (쉼표로 구분) |
| `ALLOWED_EMAIL_DOMAINS` | 회사 도메인(쉼표 구분). 이메일 인증을 마친 이 도메인 계정은 누구나 일반 사용자로 허용하고 화면에 가입을 엽니다. Supabase의 Confirm email이 켜져 있어야 안전합니다 |
| `AUTH_OPEN_SIGNUP` | 이메일 인증을 마친 사람의 가입 허용. Supabase의 Confirm email이 켜져 있어야 안전합니다 |
| `AUTH_URL_SECRET` | 영상·자막·PPT 다운로드 주소 서명 키 |
| `USER_DAILY_CHARS`, `USER_DAILY_JOBS` | 계정별 하루 한도 (기본 2,000자 / 3회). 0 = 제한 없음 |
| `GLOSSARY_MAX_ENTRIES` | 나만의 용어 사전 계정당 낱말 수 (기본 500) |

AI 서비스 주소(`ANTHROPIC_BASE_URL`, `ELEVENLABS_BASE_URL`, `OPENROUTER_BASE_URL`)와 렌더용 브라우저(`RENDER_BROWSER_EXECUTABLE`, `RENDER_CHROME_MODE`)는 [Install.md](Install.md) 4절을, 설치 점검은 `cd server && .venv/bin/python -m api.doctor` 를 보세요.

그 밖의 설정(`DATABASE_URL`, `CORS_ORIGINS`, 렌더 제한 시간, 목소리 속도·안정성, 동시 작업 수 등)은 `server/core/config.py`와 `server/api/settings.py`를 참고하세요.

## 테스트

```bash
cd server && .venv/bin/pytest -q   # 실제 API를 부르지 않음 (서버를 끈 상태에서 실행)
npm test                           # 화면 로직 테스트
npm run lint
```

## 라이선스 참고

- FFmpeg는 GPL 빌드를 사용합니다. 서버에서 영상만 제공하는 방식은 문제가 적지만, 프로그램 자체를 배포할 때는 재배포 조건을 확인해야 합니다. H.264/AAC 코덱 특허는 사용자 책임입니다.
- 직접 의존성은 MIT/BSD/Apache 계열입니다.
- 로고 사용 허가는 확인 중입니다.
