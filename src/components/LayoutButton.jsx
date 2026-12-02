// 재생바의 [화면 배치] 버튼 (대본 수정 화면만, 자막(CC) 버튼 바로 왼쪽). 아이콘만 있고 글자는 없다.
// VideoPlayer 는 이 버튼을 한 줄로만 그린다 (다른 재생바 버튼 작업과 겹치지 않게 모양·꺼짐 처리는 여기에 둔다).
// blocked: 누를 수 없는 이유 (원본 슬라이드 그림 장면 등). 이유가 마우스를 올렸을 때 보이도록 disabled 대신 aria-disabled 를 쓴다.
// text: 영상을 불러오지 못했을 때 안내 상자 안에 [다시 불러오기] 아래 글자 버튼으로 (재생바가 가려져도 배치는 고칠 수 있게)
export const LAYOUT_TITLE = '화면 배치 (제목·사진·글상자 옮기기, 화면 글 고치기)'

export default function LayoutButton({ open, blocked, controls, onToggle, text = false }) {
  return (
    <button
      type="button" className={text ? 'layout-btn layout-btn-text' : `player-btn layout-btn${open ? ' is-on' : ''}`} aria-label={text ? undefined : '화면 배치'}
      title={blocked || LAYOUT_TITLE} aria-disabled={blocked ? 'true' : undefined} aria-expanded={open} aria-controls={controls}
      onClick={() => { if (!blocked) onToggle() }}
    >
      <svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <rect x="3" y="4" width="18" height="16" rx="2" />
        <rect x="6" y="7" width="7" height="6" rx="1" fill="currentColor" />
        <path d="M15 9h3M15 12h3M6 16h12" />
      </svg>
      {text && '화면 배치 고치기'}
    </button>
  )
}
