import { useCallback, useEffect, useId, useRef, useState } from 'react'

// 확인 상자 (공용): 화면 안에 띄우는 <dialog> 라서 뒤 화면은 막히고 Esc 와 바깥 클릭은 [취소]와 같다.
// primary: 'cancel' 이면 취소 쪽이 강조(처음 초점)되고 확인은 흐린 버튼 (되돌릴 수 없는 일: 수정한 내용 버리기), 'confirm' 이면 확인이 강조된다.
// 흐린 버튼이 왼쪽, 강조 버튼이 오른쪽 끝.
export default function ConfirmDialog({ title, text, confirmLabel, cancelLabel = '취소', primary = 'confirm', onConfirm, onCancel }) {
  const ref = useRef(null)
  const id = useId()
  useEffect(() => {
    const d = ref.current
    if (d && !d.open) d.showModal()
  }, [])
  const confirm = <button key="confirm" type="button" className={primary === 'confirm' ? 'primary' : 'ghost'} autoFocus={primary === 'confirm'} onClick={onConfirm}>{confirmLabel}</button>
  const cancel = <button key="cancel" type="button" className={primary === 'cancel' ? 'primary' : 'ghost'} autoFocus={primary === 'cancel'} onClick={onCancel}>{cancelLabel}</button>
  return (
    <dialog
      ref={ref} className="leave-confirm" aria-labelledby={`${id}-title`} aria-describedby={`${id}-text`}
      onCancel={(e) => { e.preventDefault(); onCancel() }}
      onClick={(e) => e.target === e.currentTarget && onCancel()} // 바깥 어두운 곳을 누르면 닫기
    >
      <h3 id={`${id}-title`} className="leave-confirm-title">{title}</h3>
      <p id={`${id}-text`} className="leave-confirm-text">{text}</p>
      <div className="leave-confirm-actions">
        {primary === 'confirm' ? [cancel, confirm] : [confirm, cancel]}
      </div>
    </dialog>
  )
}

// 흐름 중간에 "계속할까요?"를 물을 때: const [ask, dialog] = useConfirm() → if (!(await ask({ title, text, confirmLabel }))) return, 화면에 {dialog}
export function useConfirm() {
  const [opts, setOpts] = useState(null)
  const resolver = useRef(null)
  const ask = useCallback((o) => new Promise((resolve) => {
    resolver.current = resolve
    setOpts(o)
  }), [])
  const close = (ok) => {
    const resolve = resolver.current
    resolver.current = null
    setOpts(null)
    if (resolve) resolve(ok)
  }
  const dialog = opts ? <ConfirmDialog {...opts} onConfirm={() => close(true)} onCancel={() => close(false)} /> : null
  return [ask, dialog]
}
