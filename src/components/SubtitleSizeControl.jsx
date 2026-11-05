import { clampSize, sizeLabel } from '../lib/subtitleSize'
import './SubtitleSize.css'

// 자막 크기 막대 (대본 수정 화면, 영상 바로 아래): "자막 크기  가 ━━●━━ 가  120%  [모든 장면에 적용]"
// range: {min, max, step, default} (lib/subtitleSize.sizeRange). 값은 퍼센트 정수이고 고르는 중인 값만 바꾼다 (저장은 [이대로 만들기]).
// 슬라이더를 두 번 누르면 기본 크기로 돌아가고, 화살표 키는 range 입력 그대로 한 단계씩 움직인다.
// note: 범위가 줄어든 장면의 짧은 안내 (그림 화면). 저장된 값과 다르면 "저장 전" 표시를 붙인다.
export default function SubtitleSizeControl({ value, saved, range, disabled, note, onChange, onApplyAll }) {
  if (!range) return null
  const changed = value !== saved
  return (
    <div className="subtitle-size">
      <div className="subtitle-size-bar">
        <span className="subtitle-size-label" id="subtitle-size-label">자막 크기</span>
        <span className="subtitle-size-ga is-small" aria-hidden="true">가</span>
        <input
          type="range" className="subtitle-size-range" aria-label="자막 크기" aria-describedby={note ? 'subtitle-size-note' : undefined}
          aria-valuetext={sizeLabel(value)} min={range.min} max={range.max} step={range.step} value={value} disabled={disabled}
          style={{ '--fill': `${((value - range.min) / (range.max - range.min || 1)) * 100}%` }}
          onChange={(e) => onChange(clampSize(e.target.value, range))}
          onDoubleClick={() => !disabled && onChange(range.default)}
          title="두 번 누르면 기본 크기로"
        />
        <span className="subtitle-size-ga is-large" aria-hidden="true">가</span>
        <output className="subtitle-size-value" aria-live="polite">
          {sizeLabel(value)}
          {changed && <span className="subtitle-size-pending"> · 저장 전</span>}
        </output>
        <button type="button" className="subtitle-size-all" disabled={disabled} onClick={() => onApplyAll(value)}>
          모든 장면에 적용
        </button>
      </div>
      {note && <p className="subtitle-size-note" id="subtitle-size-note">{note}</p>}
    </div>
  )
}
