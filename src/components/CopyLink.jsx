import { useEffect, useRef, useState } from 'react'

// 주소 복사 버튼 (결과 화면의 [링크 복사], 카카오톡 안내의 [주소 복사]). url 은 부르는 쪽이 만든다 (lib/format.js shareLink: 서명·토큰·이메일 없이 #job=… 만).
// 복사되면 "링크를 복사했어요"를 3초 보여 준다 (화면 낭독기도 읽게 role=status 는 늘 그려 둔다).
// 복사가 막힌 브라우저(카카오톡 안의 브라우저, http 주소, 권한 거절)에서는 주소를 읽기 전용 칸에 보여 주고 전체 선택해 둔다: 길게 눌러(또는 Ctrl+C) 복사한다
export default function CopyLink({ url, label = '링크 복사', doneText = '링크를 복사했어요' }) {
  const [state, setState] = useState('idle') // idle | copied | manual
  const input = useRef(null)
  const timer = useRef(null)
  useEffect(() => () => clearTimeout(timer.current), [])
  useEffect(() => {
    if (state === 'manual' && input.current) {
      input.current.focus()
      input.current.select()
    }
  }, [state])
  if (!url) return null

  async function copy() {
    clearTimeout(timer.current)
    try {
      if (!window.isSecureContext || !navigator.clipboard || !navigator.clipboard.writeText) throw new Error('clipboard_unavailable')
      await navigator.clipboard.writeText(url)
      setState('copied')
      timer.current = setTimeout(() => setState((s) => (s === 'copied' ? 'idle' : s)), 3000)
    } catch {
      setState('manual')
    }
  }

  return (
    <div className="copy-link">
      <div className="copy-link-row">
        <button type="button" className="copy-link-button" onClick={copy}>
          <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false"
            fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M10 14a4 4 0 0 0 5.66 0l3-3a4 4 0 0 0-5.66-5.66l-1 1M14 10a4 4 0 0 0-5.66 0l-3 3a4 4 0 0 0 5.66 5.66l1-1" />
          </svg>
          {label}
        </button>
        <span className="copy-link-done" role="status">{state === 'copied' ? doneText : ''}</span>
      </div>
      {state === 'manual' && (
        <label className="copy-link-manual">
          <span className="muted">이 브라우저에서는 바로 복사할 수 없어요. 아래 주소를 길게 눌러(컴퓨터는 Ctrl+C) 복사해 주세요.</span>
          <input ref={input} type="text" readOnly value={url} aria-label="복사할 주소"
            onFocus={(e) => e.target.select()} onClick={(e) => e.target.select()} />
        </label>
      )}
    </div>
  )
}
