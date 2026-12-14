// 모든 테스트가 끝나면 이번 실행의 임시 폴더(작업 폴더·렌더 출력)를 지운다.
// tmpdir.js 의 확인(시스템 임시 폴더 바로 아래, edustudio-e2e- 로 시작, 링크 아님, 저장소 밖)을 통과한 경로만 지운다.
// 남은 렌더 프로세스는 API 실행기(serve_api.py)가 끝날 때 E2E_RUN_ID 로 찾아 끈다.
import { removeRunTmp } from './tmpdir.js'

export default async function globalTeardown() {
  const target = process.env.E2E_TMP
  if (!target) return
  if (!removeRunTmp(target)) console.warn('[e2e] 임시 폴더 확인을 통과하지 못해 지우지 않았어요 (E2E_TMP)')
}
