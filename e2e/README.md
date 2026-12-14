# 브라우저 E2E (Playwright)

실제 브라우저로 버튼을 눌러 끝까지 가 보는 테스트 3개입니다. 서버는 mock(외부 AI 호출 0회)으로만 돕니다.

| 파일 | 시나리오 |
|---|---|
| `tests/deck.spec.js` | ① PPT 올리기 → 진행 표시 → 결과 화면, 재생되는 영상(duration > 0)과 "영상 받기" 링크 |
| `tests/doc.spec.js` | ② TXT 올리기 → 목차 확인 → 승인 → 결과 화면에 영상 |
| `tests/edit.spec.js` | ③ PPT 영상 → 대본 수정 → 문장 하나 고치기 → 이대로 만들기 → 새 영상 버전 |

## 개발 서버에서 돌리기

```bash
cd ~/Team-project/e2e
npm ci                                   # 처음 한 번 (루트 package.json 과 따로)
npx playwright install --only-shell chromium   # 처음 한 번 (~/.cache/ms-playwright, 약 0.3GB)
nice -n 15 ionice -c3 npx playwright test       # 3개 전부
nice -n 15 ionice -c3 npx playwright test tests/doc.spec.js   # 하나만
```

- 미리 필요한 것: `server/.venv`, 루트 `node_modules`(`npm install`), `renderer/node_modules`(`pnpm install`)와 렌더용 브라우저(`cd renderer && npx remotion browser ensure`).
- 걸리는 시간: 이 서버(4코어)에서 3개 합쳐 약 8분 (① 약 1.7분, ② 약 3.8분, ③ 약 2.2분). 문서는 최소 2분짜리 영상이라 가장 깁니다.
- 실패하면 `test-results/`(trace·스크린샷)과 `playwright-report/`가 남습니다. `npx playwright show-report` 또는 `npx playwright show-trace test-results/<폴더>/trace.zip` 으로 봅니다.

## 공용 서버 주의

- **렌더는 한 번에 하나.** 이 테스트를 돌리는 동안 pytest·다른 렌더·typecheck 를 같이 돌리지 않습니다. 테스트 안에서도 workers 1, 순서대로 돕니다.
- 실행 전 `uptime`(1분 load 16 이하)을 봅니다.
- 포트는 화면 **3017**, API **8017**(127.0.0.1 에서만 엽니다). 쓰기 전에 `ss -ltn | grep -E ':(3017|8017)\b'` 로 비어 있는지 봅니다. 바꾸려면:
  `E2E_WEB_PORT=3027 E2E_API_PORT=8027 nice -n 15 ionice -c3 npx playwright test`
  (3007·3008·8000 은 다른 사람·공개 서비스가 써서 막아 두었습니다.) VS Code 포트를 Public 으로 열지 않습니다.
- 이미 떠 있는 서버는 다시 쓰지 않습니다. 포트에 누가 있으면 바로 실패합니다.

## 어떻게 안전하게 도는가

- `playwright.config.js` 가 API 와 화면을 띄우고 끝나면 끕니다. 설정은 그 파일의 webServer `env` 로만 넣습니다.
  - API(`serve_api.py`): 서버 설정 클래스가 루트 `.env` 를 읽지 않게 한 뒤, mock·진짜 실행 꺼짐·로그인 꺼짐·`ENV=dev`·키 빈 값·작업 폴더 위치를 확인하고, 하나라도 어긋나면 시작하지 않습니다 (오류에는 환경변수 이름만 씁니다).
  - 화면(`vite.e2e.config.js`): 루트 `vite.config.js` 를 그대로 쓰고 `.env` 위치(envDir)만 이 폴더로, 127.0.0.1·3017 로 바꿉니다.
  - 테스트 환경에서만 `UPLOAD_RATE_PER_MIN`·`EDIT_RATE_PER_MIN` 을 0(끔), `SLIDE_IMAGES=0`(LibreOffice 없이).
- 작업 폴더·렌더 출력은 이번 실행의 임시 폴더(`$TMPDIR/edustudio-e2e-XXXXXX`)에 두고 끝나면 지웁니다 (`global-teardown.js`, 그 이름의 폴더만).
- 시나리오가 끝나면(실패해도) 돌고 있는 작업을 취소하고 미리보기 그림까지 끝나길 기다립니다. API 가 꺼질 때 이번 실행 표식(`E2E_RUN_ID`)을 물려받은 렌더 프로세스가 남아 있으면 끕니다 (내 계정, 같은 표식만).
- 테스트가 강제로 끊겨 임시 폴더가 남았으면: `ls -d /tmp/edustudio-e2e-*` 로 보고 그 폴더만 지웁니다.

## 시험 자료

`fixtures/` 의 PPT(2장)와 TXT 는 `fixtures/make_fixtures.py` 로 만든 것입니다 (직접 쓴 가상의 내용). 바꾸려면 스크립트를 고친 뒤
`server/.venv/bin/python e2e/fixtures/make_fixtures.py` (저장소 루트에서) 로 다시 만들어 함께 커밋합니다.
③은 장면 1 mock 대본의 3번째 문장을 고치므로, PPT 내용을 바꾸면 `tests/edit.spec.js` 의 문장 번호도 확인합니다.

## CI

`.github/workflows/e2e.yml`: 화면·서버·렌더러·e2e 가 바뀐 PR 과 수동 실행에서 돕니다. Secrets 를 쓰지 않고 AI 주소를 막습니다.
실패하면 Actions 의 artifact `e2e-results` 에 trace·스크린샷이 올라갑니다.
