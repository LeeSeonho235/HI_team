// 대본 수정 화면의 음성 플레이어 (React 없음). 테스트: voicePlayer.test.js (브라우저 기능은 env 로 바꿔 끼운다)
// 음성 조각(clip)을 차례로 재생한다. 따라 읽기 스피커, "수정 부분 들어보기", 이어 듣기가 이것 하나를 함께 쓴다.
//   {kind: 'buffer', buffer, offset, duration}: 씬 음성의 한 구간이나 미리듣기 음성. WebAudio 로 재생해 구간 끝에서 정확히 멈춘다
//   {kind: 'speech', text}: 브라우저 음성 (가짜 모드처럼 음성 파일이 없을 때). 브라우저 음성이 없으면 바로 끝난 것으로 친다
// play(clips, {onClip, onDone, gap}): 앞의 재생을 멈추고 시작한다. onClip(k) k번째 조각 시작, onDone(true) 끝까지, onDone(false) 조각 실패.
//   gap: 조각 사이 쉼(ms). stop() 으로 멈추면 onDone 을 부르지 않는다 (멈춘 쪽이 상태를 정리한다)
// prime(): 누르는 순간(사용자 동작 안)에 불러 오디오를 깨워 둔다 (음성을 받은 뒤 재생하면 브라우저가 막을 수 있다)

function defaultEnv() {
  const w = typeof window !== 'undefined' ? window : {}
  const Ctx = w.AudioContext || w.webkitAudioContext
  return {
    createContext: Ctx ? () => new Ctx() : null,
    speech: w.speechSynthesis || null,
    Utterance: w.SpeechSynthesisUtterance || null,
    setTimeout: (f, ms) => setTimeout(f, ms),
    clearTimeout: (t) => clearTimeout(t),
  }
}

export function createVoicePlayer(env = defaultEnv()) {
  let ctx = null
  let run = 0 // play·stop 마다 바뀐다: 앞 재생의 늦은 콜백을 무시한다
  let current = null // 재생 중인 조각 {stop}
  let wait = null // 조각 사이 쉼 타이머

  const context = () => {
    if (!ctx) {
      if (!env.createContext) throw new Error('no_audio')
      ctx = env.createContext()
    }
    return ctx
  }

  function prime() {
    try {
      const c = context()
      if (c.state === 'suspended' && c.resume) c.resume()
    } catch {
      // 오디오가 없는 환경: 재생할 때 다시 알린다
    }
  }

  function stop() {
    run += 1
    if (wait !== null) {
      env.clearTimeout(wait)
      wait = null
    }
    if (current) {
      const c = current
      current = null
      c.stop()
    }
  }

  function playOne(clip, done) {
    let over = false
    const end = (ok) => {
      if (over) return
      over = true
      done(ok)
    }
    if (clip.kind === 'speech') {
      const synth = env.speech
      if (!synth || !env.Utterance) {
        end(true)
        return { stop() {} }
      }
      const u = new env.Utterance(clip.text)
      u.lang = 'ko-KR'
      u.onend = () => end(true)
      u.onerror = () => end(false)
      synth.speak(u)
      return { stop() { over = true; synth.cancel() } }
    }
    const c = context()
    if (c.state === 'suspended' && c.resume) c.resume()
    const src = c.createBufferSource()
    src.buffer = clip.buffer
    src.connect(c.destination)
    src.onended = () => end(true)
    const offset = Math.max(0, clip.offset || 0)
    if (clip.duration > 0) src.start(0, offset, clip.duration)
    else src.start(0, offset)
    return {
      stop() {
        over = true
        try {
          src.stop()
        } catch {
          // 이미 끝난 조각
        }
      },
    }
  }

  function play(clips, { onClip, onDone, gap = 0 } = {}) {
    stop()
    const mine = run
    let k = 0
    const next = () => {
      wait = null
      if (mine !== run) return
      if (k >= clips.length) {
        current = null
        if (onDone) onDone(true)
        return
      }
      const idx = k++
      if (onClip) onClip(idx)
      try {
        current = playOne(clips[idx], (ok) => {
          if (mine !== run) return
          current = null
          if (!ok) {
            if (onDone) onDone(false)
            return
          }
          if (gap > 0 && k < clips.length) wait = env.setTimeout(next, gap)
          else next()
        })
      } catch {
        current = null
        if (onDone) onDone(false)
      }
    }
    next()
  }

  // 받은 음성 바이트(ArrayBuffer)를 재생할 수 있는 조각 버퍼로
  const decode = (bytes) => context().decodeAudioData(bytes)

  return { play, stop, prime, decode }
}

// 버퍼 하나 전체를 재생하는 조각, 구간(초)만 재생하는 조각, 브라우저 음성 조각
export const wholeClip = (buffer) => ({ kind: 'buffer', buffer, offset: 0, duration: buffer.duration })
export const spanClip = (buffer, start, end) => ({ kind: 'buffer', buffer, offset: start, duration: Math.max(0, Math.min(end, buffer.duration) - start) })
export const speechClip = (text) => ({ kind: 'speech', text })
