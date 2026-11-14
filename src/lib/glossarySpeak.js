// 나만의 용어 사전의 읽는 법 미리 듣기 (▶). 한 번에 하나만 소리 낸다: 새로 누르면 앞의 소리는 멈춘다.
// 진짜 목소리(mp3)는 <audio> 로, mock 서버·가짜 모드는 브라우저 음성(ko-KR)으로 대신 읽는다 (영상 목소리와 다를 수 있다).
import { speakGlossary } from '../api'

let current = null // { stop }

export function stopReading() {
  if (current) current.stop()
  current = null
}

const browserVoice = () => typeof window !== 'undefined' && 'speechSynthesis' in window

// 글을 받아 소리를 낸다. 끝나면(멈추면) onEnd. 결과: 'real' | 'browser'. 실패는 ApiError 로 던진다
export async function readAloud(text, onEnd = () => {}) {
  stopReading()
  let ended = false
  const finish = () => { if (!ended) { ended = true; onEnd() } }
  const mine = { stop: finish }
  current = mine
  const res = await speakGlossary(text)
  if (current !== mine) return null // 받는 사이에 다른 걸 눌렀다
  if (res.bytes && res.mode === 'real') {
    const url = URL.createObjectURL(new Blob([res.bytes], { type: 'audio/mpeg' }))
    const audio = new Audio(url)
    const done = () => { URL.revokeObjectURL(url); finish() }
    mine.stop = () => { audio.pause(); done() }
    audio.onended = done
    audio.onerror = done
    await audio.play().catch(done)
    return 'real'
  }
  if (!browserVoice()) { finish(); return null }
  const u = new window.SpeechSynthesisUtterance(res.speech !== undefined ? res.speech : text)
  u.lang = 'ko-KR'
  u.onend = finish
  u.onerror = finish
  mine.stop = () => { window.speechSynthesis.cancel(); finish() }
  window.speechSynthesis.cancel()
  window.speechSynthesis.speak(u)
  return 'browser'
}
