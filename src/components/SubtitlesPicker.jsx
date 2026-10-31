import { useId } from 'react'
import { SUBTITLE_OPTIONS } from '../lib/subtitles'

// 자막 고르기 한 줄: 업로드(흐름 A)와 목차 확인(흐름 B)의 [영상 만들기] 줄에 둔다. 기본은 자막 없음
export default function SubtitlesPicker({ value, onChange, disabled }) {
  const id = useId()
  return (
    <span className="subtitles-pick">
      <label htmlFor={id}>자막</label>
      <select id={id} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
        {SUBTITLE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    </span>
  )
}
