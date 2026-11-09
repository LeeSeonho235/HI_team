// 대본 수정 화면의 고친 문장 미리듣기 (스피커 버튼)용 순수 함수 (React 없음). 테스트: sentenceVoice.test.js (node --test)
// 고친 문장은 서버(POST .../speak)가 그 문장 음성만 만든다. 받은 음성은 문장 글(voiceKey) 기준이라 같은 글이면 다시 만들지 않는다.

// 문장 글 기준 키: 공백만 정리한다 (서버도 같은 글이면 TTS 캐시를 쓴다)
export const voiceKey = (text) => String(text || '').replace(/\s+/g, ' ').trim()

// 스피커 상태: 기본(idle) → 만드는 중(loading) → 재생 중(playing, 일시정지 아이콘) ⇄ 일시정지(paused, 다시 누르면 이어서).
// id: 그 줄의 재생 식별자. loading·playing·paused: 지금 그 상태인 id (없으면 null)
export function speakerState({ id, loading, playing, paused }) {
  if (loading === id) return 'loading'
  if (playing === id) return 'playing'
  if (paused === id) return 'paused'
  return 'idle'
}
