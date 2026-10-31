// 실행: node --test src/lib/subtitles.test.js  (npm test 에는 넣지 않았다)
import assert from 'node:assert/strict'
import test from 'node:test'
import { OFF, SUBTITLE_OPTIONS, appendSubtitles, approveOptions, lectureSubtitles, subtitleMode, withVersion } from './subtitles.js'

const VTT = '/api/jobs/abc/lectures/1/subtitles.vtt'
const SRT = '/api/jobs/abc/lectures/1/subtitles.srt'

test('options: off first (default), values match the server', () => {
  assert.equal(OFF, 'off')
  assert.deepEqual(SUBTITLE_OPTIONS.map((o) => o.value), ['off', 'file', 'burn'])
  assert.deepEqual(SUBTITLE_OPTIONS.map((o) => o.label), ['자막 없음', '자막 파일만', '영상에 자막 넣기'])
  assert.equal(subtitleMode('file'), 'file')
  assert.equal(subtitleMode('burn'), 'burn')
  for (const bad of [undefined, null, '', 'FILE', 'on', 1]) assert.equal(subtitleMode(bad), 'off')
})

test('appendSubtitles: off leaves the upload form unchanged', () => {
  for (const v of ['off', undefined, 'bogus']) {
    const form = new FormData()
    form.append('file', 'x')
    appendSubtitles(form, v)
    assert.deepEqual([...form.keys()], ['file'])
  }
  for (const v of ['file', 'burn']) {
    const form = new FormData()
    appendSubtitles(form, v)
    assert.deepEqual(form.getAll('subtitles'), [v])
  }
})

test('approveOptions: off sends no body, same as before', () => {
  assert.deepEqual(approveOptions('off'), { method: 'POST' })
  assert.deepEqual(approveOptions(undefined), { method: 'POST' })
  assert.deepEqual(approveOptions('nope'), { method: 'POST' })
  const opt = approveOptions('burn')
  assert.equal(opt.method, 'POST')
  assert.equal(opt.headers['Content-Type'], 'application/json')
  assert.deepEqual(JSON.parse(opt.body), { subtitles: 'burn' })
})

test('withVersion matches the video ?v= rule', () => {
  assert.equal(withVersion(VTT, 0), VTT)
  assert.equal(withVersion(VTT, 2), `${VTT}?v=2`)
})

test('lectureSubtitles: only when the server gave files', () => {
  const lec = { n: 1, video_url: '/api/jobs/abc/lectures/1/video' }
  assert.equal(lectureSubtitles({ lectures: [lec] }, lec), null)
  assert.equal(lectureSubtitles(null, { subtitles: { vtt_url: VTT, srt_url: SRT } }), null)
  assert.equal(lectureSubtitles({ subtitles: 'file' }, null), null)
  assert.equal(lectureSubtitles({ subtitles: 'file' }, { subtitles: { vtt_url: VTT } }), null)
  assert.equal(lectureSubtitles({ subtitles: 'file' }, { subtitles: { vtt_url: 'https://x/a.vtt', srt_url: SRT } }), null)
})

test('lectureSubtitles: track only for file, with the same ?v= as the video', () => {
  const lec = { subtitles: { vtt_url: VTT, srt_url: SRT } }
  assert.deepEqual(lectureSubtitles({ subtitles: 'file' }, lec), { vttUrl: VTT, srtUrl: SRT, trackUrl: VTT })
  assert.deepEqual(lectureSubtitles({ subtitles: 'burn' }, lec), { vttUrl: VTT, srtUrl: SRT, trackUrl: null })
  assert.deepEqual(lectureSubtitles({ subtitles: 'file' }, lec, 3), { vttUrl: `${VTT}?v=3`, srtUrl: `${SRT}?v=3`, trackUrl: `${VTT}?v=3` })
})
