// 여러 장면을 이어서 다시 만들 때, 앞 장면이 끝난 직후 서버가 아직 "작업 중"으로 보고 edit_busy(409)로 거절하는 짧은 틈을 건너간다.
// 연속 시작 경로에만 쓴다: 사용자가 직접 처음 누른 장면의 거절은 재시도하지 않고 바로 보여 준다.
export const BUSY_RETRY_MAX = 5
export const BUSY_RETRY_MS = 700

const defaultSleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

// fn 이 code === 'edit_busy' 로 거절되면 delayMs 간격으로 최대 retries 번 더 시도한다. 다른 오류나 마지막 거절은 그대로 던진다.
// shouldStop: 화면이 닫혔으면 true (기다린 뒤 더 시도하지 않고 마지막 오류를 던진다)
export async function retryOnBusy(fn, { retries = BUSY_RETRY_MAX, delayMs = BUSY_RETRY_MS, sleep = defaultSleep, shouldStop = () => false } = {}) {
  for (let i = 0; ; i++) {
    try {
      return await fn()
    } catch (e) {
      if (!e || e.code !== 'edit_busy' || i >= retries) throw e
      await sleep(delayMs)
      if (shouldStop()) throw e
    }
  }
}
