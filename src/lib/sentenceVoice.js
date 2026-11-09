// 대본 수정 화면의 문장 미리듣기 (스피커 버튼)용 순수 함수 (React 없음). 테스트: sentenceVoice.test.js (node --test)
// 고친 문장은 서버(POST .../speak)가 그 문장 음성만 만들고, 고치지 않은 문장은 지금 영상의 그 구간을 재생한다.
// 만든 음성과 "들어 봄"은 문장 글(voiceKey) 기준이라 같은 글이면 다시 만들지 않고, 다른 씬의 같은 글도 들은 것으로 친다.
import { changedLines } from './sceneScript.js'

// 문장 글 기준 키: 공백만 정리한다 (서버도 같은 글이면 TTS 캐시를 쓴다)
export const voiceKey = (text) => String(text || '').replace(/\s+/g, ' ').trim()
const bare = (text) => String(text || '').replace(/\s+/g, '')

// 고치지 않은 문장 lines[i] 의 원래 음성 구간 {start, end} (씬 기준 초).
// 1) 서버가 준 문장별 음성 시각(scene.sentences, 마커 자리 공백이 다를 수 있어 공백을 빼고 비교)에서 같은 글의 몇 번째인지로 찾고,
// 2) 없으면(예전 서버, 가짜 모드) 저장된 대본의 어림 시각(base: 저장된 대본의 sentenceTimeline)에서 같은 원문으로 찾는다. 못 찾으면 null
export function originalSpan(lines, i, base, sentences) {
  const line = lines[i]
  if (!line) return null
  const key = bare(line.text)
  const nth = lines.slice(0, i).filter((l) => bare(l.text) === key).length
  const found = (sentences || []).filter((s) => s && bare(s.text) === key)[nth]
  if (found && Number.isFinite(found.start) && Number.isFinite(found.end) && found.end > found.start) return { start: found.start, end: found.end }
  const nthRaw = lines.slice(0, i).filter((l) => l.raw === line.raw).length
  const b = (base || []).filter((l) => l.raw === line.raw)[nthRaw]
  return b && b.end > b.start ? { start: b.start, end: b.end } : null
}

// [이대로 만들기] 아래 숫자: 고친 문장 수(씬 카드 숫자의 합)와 그중 아직 안 들어 본 음성 수.
// entries: [{script, saved}] (씬마다 고쳐 둔 대본과 저장된 대본, 고친 게 없으면 script 가 undefined). heard: 들어 본 문장 키 Set
export function voiceSummary(entries, heard) {
  let edited = 0
  let unheard = 0
  for (const { script, saved } of entries || []) {
    const { added, removed } = changedLines(script, saved)
    edited += Math.max(added.length, removed)
    unheard += added.filter((l) => !(heard && heard.has(voiceKey(l.text)))).length
  }
  return { edited, unheard }
}

// 스피커 상태: 기본(idle) → 만드는 중(loading) → 재생 중(playing) → 확인 완료(heard, 고친 문장만).
// 고쳤는데 아직 안 들어 봤으면 unheard (빨간 스피커 + "수정됨 · 음성 아직 안 들어봄").
// id: 그 줄의 재생 식별자 (loading·playing 과 비교), key: 문장 글 키 (heard 와 비교)
export function speakerState({ edited, id, key, loading, playing, heard }) {
  if (loading === id) return 'loading'
  if (playing === id) return 'playing'
  if (!edited) return 'idle'
  return heard && heard.has(key) ? 'heard' : 'unheard'
}
