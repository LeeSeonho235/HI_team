// 브라우저 E2E 설정. 실행: cd e2e && nice -n 15 ionice -c3 npx playwright test (README.md)
// - API(mock)와 화면(vite 개발 서버)을 webServer 로 띄우고 끝나면 끈다. 이미 떠 있는 서버는 다시 쓰지 않는다 (남의 서버에 붙지 않게)
// - 설정은 아래 env 로만 넣는다: API 는 serve_api.py 가, 화면은 vite.e2e.config.js 가 .env 를 읽지 않는다
// - 렌더는 한 번에 하나: workers 1, 순서대로. 작업 폴더·렌더 출력은 이번 실행의 임시 폴더에 두고 끝나면 지운다
// - 환경변수 값은 로그에 찍지 않는다 (오류에는 이름만)
import { basename, dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig, devices } from '@playwright/test'
import { ensureRunTmp } from './tmpdir.js'

const E2E_DIR = dirname(fileURLToPath(import.meta.url))
const REPO = resolve(E2E_DIR, '..')
// 다른 사람·공개 서비스가 쓰는 포트 (개발 화면 3007·3008, 공개 API 8000)
const RESERVED_PORTS = new Set([3007, 3008, 8000])

function portFrom(name, fallback) {
  const raw = process.env[name]
  const port = raw === undefined || raw === '' ? fallback : Number(raw)
  if (!Number.isInteger(port) || port < 1024 || port > 65535 || RESERVED_PORTS.has(port)) {
    throw new Error(`[e2e] ${name} 를 확인해 주세요 (1024~65535, 3007·3008·8000 은 쓰지 않음)`)
  }
  return port
}

const WEB_PORT = portFrom('E2E_WEB_PORT', 3017)
const API_PORT = portFrom('E2E_API_PORT', 8017)
if (WEB_PORT === API_PORT) throw new Error('[e2e] E2E_WEB_PORT 와 E2E_API_PORT 가 같아요')

const TMP = ensureRunTmp()
if (!TMP) throw new Error('[e2e] E2E_TMP 를 확인해 주세요 (시스템 임시 폴더 아래 edustudio-e2e- 로 시작하는 폴더)')
const PYTHON = join(REPO, 'server', '.venv', 'bin', 'python')

// 진짜 키·토큰은 빈 값으로 덮는다 (이 테스트를 띄운 셸에 남아 있어도 넘어가지 않게)
const NO_KEYS = { ANTHROPIC_API_KEY: '', ELEVENLABS_API_KEY: '', OPENROUTER_API_KEY: '', WEB_ADMIN_TOKEN: '' }

const API_ENV = {
  ...NO_KEYS,
  PROVIDER_MODE: 'mock',
  WEB_ALLOW_REAL: '0',
  WEB_REAL_AUTO: '0',
  WEB_OUTLINE_AI: '0',
  WEB_READ_PDF: '0',
  ASSIST_PROVIDER: 'mock',
  AUTH_REQUIRED: '0',
  ENV: 'dev',
  API_HOST: '127.0.0.1',
  API_PORT: String(API_PORT),
  CORS_ORIGINS: `http://127.0.0.1:${WEB_PORT}`,
  JOBS_DIR: join(TMP, 'jobs'),
  REAL_STORAGE_DIR: join(TMP, 'real'),
  GLOSSARY_STORAGE_DIR: join(TMP, 'glossary'),
  SLIDE_IMAGES: '0', // LibreOffice 없이
  UPLOAD_RATE_PER_MIN: '0', // 테스트 환경에서만 요청 한도를 끈다
  EDIT_RATE_PER_MIN: '0',
  E2E_TMP: TMP,
  E2E_RUN_ID: basename(TMP), // 이번 실행 표식: API 와 그 자손(렌더)만 갖는다. 끝날 때 serve_api.py 가 남은 자손을 이 값으로 찾아 끈다
  PYTHONUNBUFFERED: '1',
}

const WEB_ENV = {
  ...NO_KEYS,
  API_TARGET: `http://127.0.0.1:${API_PORT}`,
  E2E_WEB_PORT: String(WEB_PORT),
  VITE_SCENE_EDIT_FAKE: '0', // 대본 수정은 진짜 서버 API 로
}

export default defineConfig({
  testDir: './tests',
  outputDir: './test-results',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: Boolean(process.env.CI),
  timeout: 12 * 60_000, // 시나리오 하나 (렌더 포함)
  globalTimeout: 28 * 60_000, // CI 작업 상한 30분 안에서
  expect: { timeout: 10_000 },
  reporter: [['list'], ['html', { open: 'never', outputFolder: 'playwright-report' }]],
  globalTeardown: './global-teardown.js',
  use: {
    baseURL: `http://127.0.0.1:${WEB_PORT}`,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'off',
    locale: 'ko-KR',
    timezoneId: 'Asia/Seoul',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: [
    {
      name: 'api',
      command: `"${PYTHON}" e2e/serve_api.py`,
      cwd: REPO,
      url: `http://127.0.0.1:${API_PORT}/api/health`,
      env: API_ENV,
      reuseExistingServer: false,
      timeout: 90_000,
      stdout: 'ignore',
      stderr: 'pipe',
      gracefulShutdown: { signal: 'SIGTERM', timeout: 15_000 }, // uvicorn 이 멈춘 뒤 serve_api.py 가 남은 렌더를 정리한다
    },
    {
      name: 'web',
      command: 'node node_modules/vite/bin/vite.js --config e2e/vite.e2e.config.js',
      cwd: REPO,
      url: `http://127.0.0.1:${WEB_PORT}/`,
      env: WEB_ENV,
      reuseExistingServer: false,
      timeout: 120_000,
      stdout: 'ignore',
      stderr: 'pipe',
      gracefulShutdown: { signal: 'SIGTERM', timeout: 5_000 },
    },
  ],
})
