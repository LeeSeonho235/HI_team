// 이번 실행의 임시 폴더 (작업 폴더·렌더 출력이 여기에 쌓인다). playwright.config.js 와 global-teardown.js 가 같이 쓴다.
// 지우기는 safeRunTmp() 를 통과한 경로만: 시스템 임시 폴더 바로 아래, 이름이 edustudio-e2e- 로 시작, 심볼릭 링크가 아닌 폴더, 저장소 밖.
import { lstatSync, mkdtempSync, realpathSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { basename, dirname, join, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'

export const TMP_PREFIX = 'edustudio-e2e-'
const REPO = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const systemTmp = () => realpathSync(tmpdir())

// 설정 파일은 주 프로세스와 작업자에서 여러 번 읽힌다: 처음 한 번만 만들고 환경변수로 넘겨 같은 폴더를 쓴다
export function ensureRunTmp() {
  if (!process.env.E2E_TMP) process.env.E2E_TMP = mkdtempSync(join(systemTmp(), TMP_PREFIX))
  return safeRunTmp(process.env.E2E_TMP)
}

// 지워도 되는 이번 실행의 임시 폴더면 그 경로, 아니면 null
export function safeRunTmp(p) {
  if (!p || typeof p !== 'string') return null
  const abs = resolve(p)
  if (abs !== p || dirname(abs) !== systemTmp() || !basename(abs).startsWith(TMP_PREFIX) || basename(abs) === TMP_PREFIX) return null
  if (abs === REPO || abs.startsWith(REPO + sep) || REPO.startsWith(abs + sep)) return null
  try {
    const st = lstatSync(abs)
    if (!st.isDirectory() || st.isSymbolicLink()) return null
  } catch {
    return null
  }
  return abs
}

// 확인을 통과한 이번 실행의 폴더만 지운다. 지웠으면 true
export function removeRunTmp(p) {
  const safe = safeRunTmp(p)
  if (!safe) return false
  rmSync(safe, { recursive: true, force: true })
  return true
}
