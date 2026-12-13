# 설치형 설치 안내 (사내 서버)

회사 서버에 직접 설치해 운영하는 담당자를 위한 문서입니다. 개발용 설치는 [Setup.md](Setup.md), 사용법은 [README](../README.md)를 보세요.

**요약**: `cp .env.example .env` → `docker compose up -d --build` → `docker compose exec app python -m api.doctor` → 브라우저로 `http://서버:8080`.
아무 키도 넣지 않으면 **미리보기(mock) 모드**로 켜집니다. 외부 AI를 부르지 않고 소리 없는 영상을 만들므로, 설치가 잘 됐는지 비용 없이 확인할 수 있습니다.

---

## 1. 구성

```
브라우저 ──▶ web (Caddy: 화면 파일 + 앞단 프록시, 포트 8080)
                └─ /api ──▶ app (웹 API + 영상 만들기: Python, Remotion 렌더러, Chrome, LibreOffice)
                               ├─ 볼륨 data  : 작업 폴더, 하루 사용량, 용어 사전  (/data)
                               └─ 볼륨 cache : AI·음성 캐시                      (/app/tmp)
```

- 데이터베이스가 없습니다. 모든 데이터는 `data` 볼륨의 파일입니다. 백업은 이 볼륨 하나면 됩니다(8절).
- app 포트(8000)는 밖에 열지 않습니다. 밖에서는 web 만 닿습니다.
- 영상 하나를 만드는 동안 app 컨테이너가 CPU를 거의 다 씁니다(7절).

### 밖으로 나가는 연결

| 대상 | 언제 | 무엇이 나가나 | 끄는 법 |
|------|------|---------------|---------|
| Anthropic (Claude) | 실제 AI 모드 | 올린 자료의 글, 목차·장면·대본을 만드는 요청, 글자 없는 PDF의 쪽 그림 | `WEB_ALLOW_REAL` 을 끄면 mock |
| ElevenLabs | 실제 AI 모드 | 대본 글(목소리 만들기) | 위와 같음 |
| OpenRouter | AI 도우미를 쓸 때 | 장면의 화면 글·대본, 도우미 요청, 올린 사진 한 장 | `OPENROUTER_API_KEY` 비우기 또는 `ASSIST_PROVIDER=mock` |
| Supabase | 로그인을 켰을 때 | 브라우저 → 로그인, 서버 → 로그인 공개키 | `AUTH_REQUIRED` 끄기 |
| 패키지 저장소, Docker Hub, remotion.media | **이미지를 만들 때만** | 설치 파일 내려받기 | 실행 중에는 나가지 않음 |

화면 글꼴과 아이콘은 이미지 안에 들어 있어 실행 중에 바깥에서 받지 않습니다.
AI 서비스 주소는 회사 게이트웨이로 바꿀 수 있습니다(4절).

---

## 2. 준비물

- Linux x86_64 서버. (arm64 는 시험하지 않았습니다)
- Docker Engine 24 이상, **Docker Compose 2.24 이상** (`docker compose version`). `.env` 가 없어도 켜지게 하는 문법을 씁니다.
- 사양은 7절을 보세요.

---

## 3. 설치 (인터넷이 되는 서버)

저장소 루트에서:

```bash
cp .env.example .env              # 값을 채웁니다. 비워 두면 mock 모드
docker compose up -d --build      # 처음 빌드는 내려받을 것이 많아 오래 걸립니다
docker compose exec app python -m api.doctor
```

`api.doctor` 는 프로그램·글꼴·렌더러·브라우저·저장 폴더·설정을 확인하고 `[정상] [주의] [문제]` 로 알려 줍니다. 키 값은 출력하지 않습니다.
`문제 0개` 가 나오면 브라우저로 `http://서버주소:8080` 에 들어가 **PPT로 만들기**로 `samples/good_deck.pptx` 를 올려 봅니다. 소리 없는 영상이 끝까지 나오면 설치가 된 것입니다.

포트를 바꾸려면 `HTTP_PORT=80 docker compose up -d`, 버전 이름을 붙이려면 `EDUSTUDIO_VERSION=1.0.0` 을 앞에 붙입니다.

---

## 4. 폐쇄망(인터넷이 막힌 사내망)에 설치

이미지는 **인터넷이 되는 곳에서 만들고**, 파일로 옮겨 사내 서버에서 불러옵니다. 만든 이미지는 인터넷 없이 켜지고 렌더됩니다(렌더용 브라우저까지 미리 넣어 둡니다).

```bash
# 인터넷이 되는 곳 (저장소 루트)
EDUSTUDIO_VERSION=1.0.0 docker compose build
docker save edustudio-app:1.0.0 edustudio-web:1.0.0 | gzip > edustudio-1.0.0.tar.gz

# 사내 서버: 위 파일과 저장소의 docker-compose.yml, .env.example 을 함께 옮긴다
docker load < edustudio-1.0.0.tar.gz
cp .env.example .env
EDUSTUDIO_VERSION=1.0.0 docker compose up -d --no-build
docker compose exec app python -m api.doctor
```

### 실제 AI(목소리 있는 영상)를 쓰려면

대본과 목소리는 외부 AI(Anthropic, ElevenLabs)가 만듭니다. 폐쇄망에서도 이 두 곳에는 닿아야 합니다. 방법은 셋입니다.

1. **방화벽 예외**: 1절 표의 주소만 열어 줍니다.
2. **회사 프록시**: `HTTPS_PROXY` 로 지정합니다.
3. **회사 AI 게이트웨이**: 주소를 바꿉니다. 게이트웨이가 **같은 API 형식**(Anthropic `/v1/messages`, `x-api-key` 헤더 / ElevenLabs `/v1/text-to-speech/...`)을 그대로 넘겨줘야 합니다.
   ```
   ANTHROPIC_BASE_URL=https://ai-gateway.회사도메인/anthropic
   ELEVENLABS_BASE_URL=https://ai-gateway.회사도메인/elevenlabs
   ```
   인증 헤더가 다른 게이트웨이, AWS Bedrock·Google Vertex 를 거치는 방식은 아직 지원하지 않습니다(12절).

`python -m api.doctor --network` 로 각 주소에 닿는지 확인할 수 있습니다(키는 보내지 않습니다).

### 회사 프록시와 회사 인증서

저장소 루트에 `docker-compose.override.yml` 을 만들면 `docker compose` 가 자동으로 함께 읽습니다.

```yaml
services:
  app:
    environment:
      HTTPS_PROXY: http://proxy.회사도메인:8080
      NO_PROXY: localhost,127.0.0.1,app,web
      SSL_CERT_FILE: /certs/ca-bundle.pem   # 기본 인증서 묶음에 회사 인증서를 합친 파일
    volumes:
      - ./certs:/certs:ro
```

### 서버에 있는 Chrome 쓰기 (선택)

이미지 안에 렌더용 브라우저가 이미 들어 있으므로 보통은 필요 없습니다. 보안 정책상 회사가 승인한 Chrome 만 써야 하면:

```
RENDER_BROWSER_EXECUTABLE=/usr/bin/google-chrome
RENDER_CHROME_MODE=chrome-for-testing
```

이 방식(Chrome for Testing 158)으로 견본 PPT 8장면을 인터넷 없이 끝까지 만드는 것을 확인했습니다.

---

## 5. 로그인 (사내 이메일)

사내 설치여도 로그인을 켜기를 권장합니다. 꺼져 있으면 접속한 누구나 모든 작업과 대본을 볼 수 있습니다.

`.env` 의 `ENV` 는 서버가 어디에 열려 있는지에 따라 정합니다.

- **인터넷에 열린 서버**: `ENV=prod` 를 두고 로그인을 반드시 켭니다. `ENV=prod`(또는 `production`)인데 로그인이 꺼져 있으면 서버가 시작을 거절합니다 (mock 모드여도 같습니다).
- **로그인을 켤 수 없는 폐쇄망**(아래 "Supabase 에 닿을 수 없는 폐쇄망"): `ENV=dev`(기본값)로 둡니다. 서버는 켜지지만 로그인 없이 열려 있으므로 `api.doctor` 의 로그인 `[주의]` 를 확인합니다.

지금 로그인은 **Supabase**(클라우드)를 씁니다. 브라우저와 서버 모두 `*.supabase.co` 에 닿아야 합니다.

**회사 이메일을 가진 사람만 쓰게 하려면** (`.env`):

```
AUTH_REQUIRED=1
SUPABASE_URL=https://<프로젝트>.supabase.co
SUPABASE_ANON_KEY=<Publishable key>
ADMIN_EMAILS=관리자@회사도메인
ALLOWED_EMAIL_DOMAINS=회사도메인          # 예: example.com (하위 도메인은 따로 적음)
AUTH_URL_SECRET=<긴 무작위 값>             # 예: python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Supabase 대시보드에서 할 일:
- Authentication → Providers → Email 켜기, **Confirm email 켜기 (필수)**. 끄면 남의 회사 주소로 인증 없이 가입할 수 있습니다.
- Authentication → URL Configuration 의 Site URL 과 Redirect URLs 에 사내 주소(예: `http://edustudio.회사도메인:8080`)를 넣습니다.

이렇게 하면 로그인 화면에 **가입하기**와 "회사 이메일(@회사도메인)로 가입해 주세요" 안내가 나옵니다. 메일 인증을 마친 회사 계정은 일반 사용자로 들어오고, 관리자는 `ADMIN_EMAILS` 에 적은 계정뿐입니다. 회사가 Google Workspace 를 쓰면 **Google로 계속하기**로 들어온 계정도 같은 규칙(회사 도메인 + 인증된 이메일)을 따릅니다.

**Supabase 에 닿을 수 없는 폐쇄망이면** 지금 방식의 로그인은 쓸 수 없습니다. 이때는 `ENV=dev` 로 두어야 서버가 켜집니다 (`ENV=prod` 면 시작을 거절합니다). 로그인을 켜는 선택지는 Supabase 주소만 방화벽에서 열기, 회사 SSO(OIDC) 연동(추가 개발 필요), Supabase 자체 설치입니다. 회사 정책을 확인한 뒤 정합니다.

---

## 6. 설정 값

모든 설정은 `.env` 한 파일에 있습니다. 목록과 기본값은 [.env.example](../.env.example), 자세한 뜻은 [Setup.md](Setup.md)에 있습니다.
값을 바꾼 뒤에는 `docker compose up -d` 로 다시 만듭니다(작업 중인 영상이 있으면 끝난 뒤에).

`API_HOST`, `JOBS_DIR`, `REAL_STORAGE_DIR` 는 `docker-compose.yml` 이 정하므로 `.env` 에 적어도 쓰이지 않습니다.

| 하고 싶은 것 | 설정 |
|--------------|------|
| 목소리 있는 영상 | `ANTHROPIC_API_KEY`, `ELEVENLABS_API_KEY`, `ELEVENLABS_DEFAULT_VOICE_ID`, `WEB_ALLOW_REAL=1`, `WEB_REAL_AUTO=1`, `WEB_ADMIN_TOKEN` |
| 비용 한도 | `REAL_DAILY_CHARS`, `REAL_DAILY_JOBS`, `USER_DAILY_CHARS`, `USER_DAILY_JOBS` (0 = 제한 없음. 운영 서버에서는 끄지 않습니다) |
| AI 도우미 | `OPENROUTER_API_KEY` |
| 로그인 | 5절 |
| 회사 게이트웨이·프록시 | 4절 |
| 저장 작업 수 상한 | `MAX_STORED_JOBS` (기본 100. 넘으면 새 작업을 거절하니 8절의 정리를 함께) |

---

## 7. 서버 사양과 동시 작업

시간 대부분이 장면을 영상으로 그리는 데 들어가며, CPU 코어 수에 거의 비례합니다.

| 측정 | 결과 |
|------|------|
| 개발 서버, 내레이션 영상 10장면 (README) | 약 3분 30초 |
| 2코어 작업 환경, mock 8장면(4분 31초 영상) | 약 12분 40초 |

- 출발점은 **4코어 이상·메모리 8GB 이상·디스크 50GB 이상**으로 잡고, 아래처럼 직접 재서 조정하세요. 이 숫자는 측정값이 아니라 출발점입니다.
- 장면 하나를 그리는 Chrome 탭 수는 `RENDER_CONCURRENCY` 입니다(기본 min(2, 코어 수)). 코어가 많으면 4~8 로 올려 봅니다.
- 동시에 만드는 영상은 **1건**입니다(`MAX_RUNNING_JOBS` 기본 1). 다른 작업이 만드는 중이면 대기열 없이 "다시 시도" 안내가 나옵니다. 1을 넘기는 설정은 아직 충분히 시험하지 않았습니다.

측정 (설치 후, 외부 호출 0회):

```bash
docker compose exec app sh -c 'time python -m pipeline.deck_to_video ../samples/good_deck.pptx --out /data/bench --style explainer'
docker compose exec app rm -rf /data/bench
```

---

## 8. 백업 · 정리 · 업데이트 · 되돌리기

**백업** (작업이 돌지 않을 때):

```bash
docker compose exec -T app tar czf - -C /data . > edustudio-data-$(date +%F).tgz
```

`cache` 볼륨은 백업하지 않아도 됩니다. 지우면 같은 대본을 다시 만들 때 AI·음성을 다시 불러 비용이 듭니다.

**되살리기** (빈 서버에서, 같은 버전으로 켠 뒤):

```bash
docker compose exec -T app tar xzf - -C /data < edustudio-data-2026-12-12.tgz
docker compose restart app
```

**오래된 작업 정리**: `docker compose exec app python -m api.cleanup --help`

**업데이트**: 새 버전 이미지를 받은 뒤 **먼저 백업**하고 `EDUSTUDIO_VERSION=<새 버전> docker compose up -d`. 볼륨은 그대로 남습니다.
화면 모양이 바뀐 버전이면 예전 영상은 처음 고칠 때 장면을 모두 다시 그립니다(`renderer/RENDER_EPOCH`).

**되돌리기**: `EDUSTUDIO_VERSION=<이전 버전> docker compose up -d`. 새 버전이 만든 작업 폴더를 이전 버전이 읽지 못할 수 있으니, 업데이트 직전 백업으로 되살리는 것이 안전합니다.

---

## 9. 점검과 문제 해결

```bash
docker compose ps                                    # 두 컨테이너가 healthy / running 인지
docker compose exec app python -m api.doctor         # 설치 점검
docker compose exec app python -m api.doctor --network   # + 외부 주소에 닿는지
docker compose logs -f app                           # 서버 로그
```

| 증상 | 확인할 것 |
|------|-----------|
| 렌더가 시작하자마자 실패 | `api.doctor` 의 렌더용 브라우저. 이미지를 다시 빌드했는지, `RENDER_BROWSER_EXECUTABLE` 경로가 맞는지 |
| 원본 슬라이드 그림의 한글이 네모로 나옴 | `api.doctor` 의 한글 글꼴 |
| "저장된 작업이 너무 많습니다" | `MAX_STORED_JOBS`, 8절의 정리 |
| 로그인 뒤 "사용할 수 없는 계정이에요" | `ALLOWED_EMAILS`·`ALLOWED_EMAIL_DOMAINS` 에 있는지, 메일 인증을 마쳤는지 |
| 서버를 다시 켠 뒤 영상 내려받기 링크가 안 됨 | `AUTH_URL_SECRET` 을 정했는지 |
| 실제 AI 모드인데 "설정이 안 됨" | `api.doctor` 의 실제 AI 실행 줄에 빠진 값 이름이 나옵니다 |
| 외부 AI 호출이 시간 초과 | `api.doctor --network`, 프록시·인증서(4절) |

---

## 10. https

보통은 회사 로드밸런서가 https 를 맡고 이 서버는 http(8080)로 받습니다.
web 컨테이너에서 직접 회사 인증서로 https 를 하려면 `deploy/docker/Caddyfile` 을 복사해 사이트 블록 안에 `tls /certs/cert.pem /certs/key.pem` 을 넣고, override 로 바꿔 끼웁니다.

```yaml
services:
  web:
    environment:
      SITE_ADDRESS: edustudio.회사도메인
    ports: ["443:443"]
    volumes:
      - ./Caddyfile.https:/etc/caddy/Caddyfile:ro
      - ./certs:/certs:ro
```

---

## 11. 법무·라이선스 확인 (설치형은 "배포"입니다)

개발팀이 공개 자료로 정리한 확인 목록이며 법률 자문이 아닙니다.

- **Remotion**(영상 렌더): 3명을 넘는 영리 조직은 회사 라이선스가 필요할 수 있습니다. 실제로 쓰는 회사 명의로 사야 하는지 확인합니다.
- **렌더러에 들어 있는 FFmpeg**(Remotion 이 제공): GPL 옵션으로 빌드돼 있습니다(`npx remotion ffmpeg -version`). 우리가 이미지를 만들어 넘기는지, 회사가 저장소에서 직접 빌드하는지에 따라 의무가 달라질 수 있습니다.
- **이미지 안의 시스템 패키지**(Debian: LibreOffice, poppler, 글꼴 등)도 각자 라이선스가 있습니다.
- **글꼴·아이콘**: Pretendard(OFL), Lucide(ISC) — [assets/LICENSES.md](../assets/LICENSES.md).
- **외부 AI 약관**: ElevenLabs 상업 이용 조건(요금제별), Anthropic 이용 약관. 계약 주체(우리/회사)를 정합니다.
- **화면의 회사 로고** 사용 허가.

---

## 12. 아직 안 된 것

회사 정책을 확인한 뒤 이어서 만들 것들입니다.

- 회사 SSO(OIDC·SAML) 직접 연동, Supabase 없이 로그인
- 인증 방식이 다른 AI 게이트웨이, AWS Bedrock·Google Vertex 경유
- 작업 대기열(지금은 동시 1건, 바쁘면 거절)과 여러 서버로 늘리기
- 작업 폴더 형식 버전과 자동 변환(업데이트·되돌리기를 더 안전하게)
