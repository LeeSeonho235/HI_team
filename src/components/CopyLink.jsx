import { useEffect, useRef, useState } from 'react'

// 주소 복사 버튼 (결과 화면의 [링크 복사], 카카오톡 안내의 [주소 복사]). url 은 부르는 쪽이 만든다 (lib/format.js shareLink: 서명·토큰·이메일 없이 #job=… 만).
// 복사되면 "링크를 복사했어요"를 3초 보여 준다 (화면 낭독기도 읽게 role=status 는 늘 그려 둔다).
// 복사가 막힌 브라우저(카카오톡 안의 브라우저, http 주소, 권한 거절)에서는 주소를 읽기 전용 칸에 보여 주고 전체 선택해 둔다: 길게 눌러(또는 Ctrl+C) 복사한다
// 주소가 아닌 글도 복사한다 (수강 현황의 [안 본 사람 이메일 복사]): hint·fieldLabel 로 안내를 바꾸고, multiline 이면 여러 줄 칸에 보여 준다. icon: 'link'(사슬) | 'copy'(겹친 네모)
const MANUAL_HINT = '이 브라우저에서는 바로 복사할 수 없어요. 아래 주소를 길게 눌러(컴퓨터는 Ctrl+C) 복사해 주세요.'
export default function CopyLink({ url, label = '링크 복사', doneText = '링크를 복사했어요', hint = MANUAL_HINT, fieldLabel = '복사할 주소', multiline = false, icon = 'link' }) {
  const [state, setState] = useState('idle') // idle | copied | manual
  const input = useRef(null)
  const timer = useRef(null)
  useEffect(() => () => clearTimeout(timer.current), [])
  useEffect(() => { setState((s) => (s === 'manual' ? s : 'idle')) }, [url]) // 복사할 글이 바뀌면 "복사했어요"를 지운다 (직접 복사 칸은 새 글로 남긴다)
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
            {icon === 'copy' ? (
              <><rect x="9" y="9" width="11" height="11" rx="2" /><path d="M5 15V6a2 2 0 0 1 2-2h9" /></>
            ) : (
              <path d="M10 14a4 4 0 0 0 5.66 0l3-3a4 4 0 0 0-5.66-5.66l-1 1M14 10a4 4 0 0 0-5.66 0l-3 3a4 4 0 0 0 5.66 5.66l1-1" />
            )}
          </svg>
          {label}
        </button>
        <span className="copy-link-done" role="status">{state === 'copied' ? doneText : ''}</span>
      </div>
      {state === 'manual' && (
        <label className="copy-link-manual">
          <span className="muted">{hint}</span>
          {multiline ? (
            <textarea ref={input} readOnly rows={3} value={url} aria-label={fieldLabel}
              onFocus={(e) => e.target.select()} onClick={(e) => e.target.select()} />
          ) : (
            <input ref={input} type="text" readOnly value={url} aria-label={fieldLabel}
              onFocus={(e) => e.target.select()} onClick={(e) => e.target.select()} />
          )}
        </label>
      )}
    </div>
  )
}
