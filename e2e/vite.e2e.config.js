// E2E 전용 화면 설정: 루트 vite.config.js 를 그대로 쓰고 세 가지만 바꾼다.
// 1. envDir 을 이 폴더(e2e/, .env 파일 없음)로: 루트 .env* 를 읽지 않는다. 설정은 playwright.config.js 의 webServer env 로만 들어온다
// 2. 127.0.0.1 에서만 연다 (루트 설정은 host: true 로 외부 접속을 허용한다)
// 3. 포트는 E2E_WEB_PORT (기본 3017), 쓰는 중이면 다른 포트로 밀리지 않고 실패한다
// 실행 위치는 저장소 루트여야 한다 (루트 설정이 renderer/public/fonts 를 실행 위치 기준으로 찾는다)
import { fileURLToPath } from 'node:url'
import { mergeConfig } from 'vite'
import base from '../vite.config.js'

const port = Number(process.env.E2E_WEB_PORT || 3017)

export default mergeConfig(base, {
  envDir: fileURLToPath(new URL('.', import.meta.url)),
  server: { host: '127.0.0.1', port, strictPort: true },
})
