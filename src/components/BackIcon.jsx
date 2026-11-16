// [← 돌아가기] 버튼의 왼쪽 화살표 (선으로 그린 아이콘). 화면마다 같은 모양을 쓰려고 한 곳에 둔다
// 대본 수정·목차 확인·대본 보기·나만의 용어 사전의 [돌아가기]
export default function BackIcon() {
  return (
    <svg className="back-icon" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"
      fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M19 12H5M11 18l-6-6 6-6" />
    </svg>
  )
}
