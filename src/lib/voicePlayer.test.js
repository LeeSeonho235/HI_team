// 실행: npm test  (Node 내장 테스트 러너. WebAudio·브라우저 음성은 가짜로 바꿔 끼운다)
import assert from 'node:assert/strict'
import test from 'node:test'
import { createVoicePlayer, speechClip, wholeClip } from './voicePlayer.js'

// 가짜 브라우저: 조각을 시작한 기록을 남기고, finish() 를 부르면 재생 중인 조각이 끝난다
function fakeEnv({ speech = true, suspended = false } = {}) {
  const log = []
  let playing = null
  const timers = []
  const ctx = {
    state: suspended ? 'suspended' : 'running',
    destination: {},
    resume() { log.push('resume'); this.state = 'running' },
    suspend() { log.push('suspend'); this.state = 'suspended' },
    createBufferSource() {
      const src = {
        connect() {},
        start(when, offset, duration) {
          log.push(['start', src.buffer.name, offset, duration])
          playing = () => src.onended()
        },
        stop() { log.push(['stop', src.buffer.name]); playing = null },
      }
      return src
    },
    decodeAudioData: async (bytes) => ({ name: `decoded:${bytes}`, duration: 9 }),
  }
  const synth = {
    speak(u) { log.push(['speak', u.text, u.lang]); playing = () => u.onend() },
    cancel() { log.push('cancel'); playing = null },
    pause() { log.push('speech-pause') },
    resume() { log.push('speech-resume') },
  }
  return {
    log,
    timers,
    finish() { const p = playing; playing = null; if (p) p() },
    env: {
      createContext: () => ctx,
      speech: speech ? synth : null,
      Utterance: speech ? function Utterance(text) { this.text = text } : null,
      setTimeout: (f, ms) => { timers.push([f, ms]); return timers.length },
      clearTimeout: () => {},
    },
  }
}

const buf = (name, duration = 10) => ({ name, duration })

test('play: 조각을 차례로, offset·duration 대로, 끝까지 들으면 onDone(true)', () => {
  const f = fakeEnv()
  const p = createVoicePlayer(f.env)
  const clips = [{ kind: 'buffer', buffer: buf('part'), offset: 2.5, duration: 1.5 }, wholeClip(buf('new', 3)), speechClip('브라우저 문장')]
  const seen = []
  let done = null
  p.play(clips, { onClip: (k) => seen.push(k), onDone: (ok) => { done = ok } })
  assert.deepEqual(f.log, [['start', 'part', 2.5, 1.5]])
  f.finish()
  assert.deepEqual(f.log.at(-1), ['start', 'new', 0, 3])
  f.finish()
  assert.deepEqual(f.log.at(-1), ['speak', '브라우저 문장', 'ko-KR'])
  assert.equal(done, null)
  f.finish()
  assert.deepEqual(seen, [0, 1, 2])
  assert.equal(done, true)
})

test('stop: 재생 중인 조각을 멈추고 다음 조각·onDone 을 부르지 않는다', () => {
  const f = fakeEnv()
  const p = createVoicePlayer(f.env)
  let done = null
  p.play([wholeClip(buf('a')), wholeClip(buf('b'))], { onDone: (ok) => { done = ok } })
  p.stop()
  assert.deepEqual(f.log, [['start', 'a', 0, 10], ['stop', 'a']])
  f.finish()
  assert.equal(done, null)
  assert.equal(f.log.length, 2)
})

test('play 를 다시 부르면 앞의 재생은 멈추고 늦게 온 끝 신호는 무시한다', () => {
  const f = fakeEnv()
  const p = createVoicePlayer(f.env)
  const done = []
  p.play([speechClip('하나')], { onDone: (ok) => done.push(['first', ok]) })
  p.play([wholeClip(buf('b'))], { onDone: (ok) => done.push(['second', ok]) })
  assert.ok(f.log.includes('cancel'))
  f.finish()
  assert.deepEqual(done, [['second', true]])
})

test('gap: 조각 사이에 쉼 (마지막 뒤에는 없다)', () => {
  const f = fakeEnv()
  const p = createVoicePlayer(f.env)
  let done = null
  p.play([wholeClip(buf('a')), wholeClip(buf('b'))], { gap: 300, onDone: (ok) => { done = ok } })
  f.finish()
  assert.equal(f.timers.length, 1)
  assert.equal(f.timers[0][1], 300)
  assert.equal(f.log.at(-1)[1], 'a') // 아직 b 는 시작 안 함
  f.timers[0][0]()
  assert.deepEqual(f.log.at(-1), ['start', 'b', 0, 10])
  f.finish()
  assert.equal(f.timers.length, 1)
  assert.equal(done, true)
})

test('브라우저 음성이 없으면 speech 조각은 바로 끝난 것으로, 실패하면 onDone(false)', () => {
  const f = fakeEnv({ speech: false })
  const p = createVoicePlayer(f.env)
  let done = null
  p.play([speechClip('없음')], { onDone: (ok) => { done = ok } })
  assert.equal(done, true)
  const g = fakeEnv()
  const q = createVoicePlayer({ ...g.env, createContext: null })
  q.play([wholeClip(buf('a'))], { onDone: (ok) => { done = ok } })
  assert.equal(done, false) // 오디오가 없는 브라우저
})

test('prime: 잠든 오디오를 깨운다 / decode', async () => {
  const f = fakeEnv({ suspended: true })
  const p = createVoicePlayer(f.env)
  p.prime()
  assert.deepEqual(f.log, ['resume'])
  assert.deepEqual(await p.decode('bytes'), { name: 'decoded:bytes', duration: 9 })
})

test('pause·resume: 음성 파일은 오디오를 멈췄다 깨우고, 끝나면 onDone(true)', () => {
  const f = fakeEnv()
  const p = createVoicePlayer(f.env)
  let done = null
  assert.equal(p.pause(), false) // 재생 중인 것이 없다
  p.play([wholeClip(buf('a'))], { onDone: (ok) => { done = ok } })
  assert.equal(p.pause(), true)
  assert.equal(p.pause(), false) // 이미 멈춤
  assert.equal(f.log.at(-1), 'suspend')
  assert.equal(p.resume(), true)
  assert.equal(f.log.at(-1), 'resume')
  assert.equal(p.resume(), false)
  f.finish()
  assert.equal(done, true)
  assert.equal(p.pause(), false) // 끝난 뒤
})

test('pause·resume: 브라우저 음성은 pause/resume, 멈춘 채 stop 하면 위치를 버리고 다음 음성을 막지 않는다', () => {
  const f = fakeEnv()
  const p = createVoicePlayer(f.env)
  p.play([speechClip('하나')])
  assert.equal(p.pause(), true)
  assert.equal(f.log.at(-1), 'speech-pause')
  assert.equal(p.resume(), true)
  assert.equal(f.log.at(-1), 'speech-resume')
  p.pause()
  p.stop()
  assert.deepEqual(f.log.slice(-2), ['cancel', 'speech-resume'])
  assert.equal(p.resume(), false) // 멈춘 위치는 버렸다
  p.play([speechClip('둘')])
  assert.deepEqual(f.log.at(-1), ['speak', '둘', 'ko-KR'])
})
