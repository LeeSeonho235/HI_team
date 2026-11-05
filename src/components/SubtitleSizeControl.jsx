import { clampStyle, liftLabel, liftMaxFor, sameStyle, sizeLabel } from '../lib/subtitleSize'
import './SubtitleSize.css'

// 자막 크기·위치 막대 (대본 수정 화면, 영상 바로 아래): "자막 크기  가 ━━●━━ 가  120%   위치  ↓ ━●━ ↑  위로 20px   [모든 장면에 적용]"
// value·saved: {scale, lift} (lib/subtitleSize.draftSize·savedSize). range: sizeRange (크기 범위와 크기별 위치 최대 liftMax).
// 고르는 중인 값만 바꾸고 저장은 [이대로 만들기]. 크기를 키워 위치가 새 최대를 넘으면 최대로 맞춘다 (clampStyle).
// 슬라이더를 두 번 누르면 기본(크기 100%, 위치 맨 아래)으로, 화살표 키는 range 입력 그대로 한 단계씩.
// note: 범위가 줄어든 장면의 짧은 안내 (그림 화면). 위치를 올릴 수 없는 장면(그림 화면)은 위치 슬라이더를 끄고 안내를 붙인다.
const fill = (v, min, max) => `${max > min ? ((v - min) / (max - min)) * 100 : 0}%`

export default function SubtitleSizeControl({ value, saved, range, disabled, note, onChange, onApplyAll }) {
  if (!range || !value) return null
  const set = (next) => onChange(clampStyle({ ...value, ...next }, range))
  const liftTop = liftMaxFor(range, value.scale)
  const liftLocked = Boolean(range.liftMax) && Object.values(range.liftMax).every((v) => !(Number(v) > 0)) // 어느 크기에서도 못 올린다 (그림 화면)
  const showLift = Boolean(range.liftMax) // 예전 서버(위치 표 없음)는 위치 슬라이더 없이 크기만
  const notes = [note, showLift && liftLocked ? '그림 화면은 자막 위치를 바꿀 수 없어요' : null].filter(Boolean)
  return (
    <div className="subtitle-size">
      <div className="subtitle-size-bar">
        <div className="subtitle-size-group">
          <span className="subtitle-size-label">자막 크기</span>
          <span className="subtitle-size-ga is-small" aria-hidden="true">가</span>
          <input
            type="range" className="subtitle-size-range" aria-label="자막 크기" aria-describedby={notes.length ? 'subtitle-size-note' : undefined}
            aria-valuetext={sizeLabel(value.scale)} min={range.min} max={range.max} step={range.step} value={value.scale} disabled={disabled}
            style={{ '--fill': fill(value.scale, range.min, range.max) }}
            onChange={(e) => set({ scale: Number(e.target.value) })}
            onDoubleClick={() => !disabled && set({ scale: range.default })}
            title="두 번 누르면 기본 크기로"
          />
          <span className="subtitle-size-ga is-large" aria-hidden="true">가</span>
          <output className="subtitle-size-value">{sizeLabel(value.scale)}</output>
        </div>
        {showLift && (
          <div className="subtitle-size-group">
            <span className="subtitle-size-label">위치</span>
            <span className="subtitle-size-arrow" aria-hidden="true">↓</span>
            <input
              type="range" className="subtitle-size-range is-short" aria-label="자막 위치" aria-describedby={notes.length ? 'subtitle-size-note' : undefined}
              aria-valuetext={liftLabel(value.lift)} min={0} max={liftTop} step={range.liftStep} value={value.lift} disabled={disabled || liftTop <= 0}
              style={{ '--fill': fill(value.lift, 0, liftTop) }}
              onChange={(e) => set({ lift: Number(e.target.value) })}
              onDoubleClick={() => !disabled && set({ lift: 0 })}
              title="두 번 누르면 맨 아래로"
            />
            <span className="subtitle-size-arrow" aria-hidden="true">↑</span>
            <output className="subtitle-size-value is-lift">{liftLabel(value.lift)}</output>
          </div>
        )}
        {!sameStyle(value, saved) && <span className="subtitle-size-pending">저장 전</span>}
        <button type="button" className="subtitle-size-all" disabled={disabled} onClick={() => onApplyAll(value)}>
          모든 장면에 적용
        </button>
      </div>
      {notes.length > 0 && <p className="subtitle-size-note" id="subtitle-size-note">{notes.join(' · ')}</p>}
    </div>
  )
}
