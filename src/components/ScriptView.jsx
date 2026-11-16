import { useEffect, useState } from 'react'
import { getScenes } from '../api'
import { cleanScript } from '../lib/sceneScript'
import { errorText } from '../lib/format'
import BackIcon from './BackIcon'

// 대본 보기 (읽기 전용): 다른 사람이 전체 공개한 영상을 볼 때 [대본 수정하기] 대신 연다 (docs/visibility/README.md).
// GET .../scenes 만 부른다. 고치기·검사·미리듣기 버튼은 없다 (서버도 만든 사람과 관리자만 받는다).
// 대본 속 강조 마커({{e1}})는 빼고 글만 보여 준다.
export default function ScriptView({ jobId, title, onClose }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let alive = true
    getScenes(jobId).then((d) => { if (alive) setData(d) }).catch((e) => { if (alive) setError(errorText(e.code)) })
    return () => { alive = false }
  }, [jobId])
  const scenes = (data && data.scenes) || []
  const lectures = (data && data.lectures) || []
  const many = lectures.length > 1
  return (
    <section className="panel script-view" aria-labelledby="script-view-title">
      <div className="result-head">
        <h2 id="script-view-title" className="panel-title">{title || '대본'} · 대본</h2>
        <button type="button" className="ghost back-button" onClick={onClose}><BackIcon />돌아가기</button>
      </div>
      <p className="muted script-view-note">다른 사람이 만든 영상이라 대본을 볼 수만 있어요.</p>
      {error && <p className="error-text" role="alert">대본을 불러오지 못했어요. {error}</p>}
      {!error && !data && <p className="muted" role="status">대본을 불러오는 중…</p>}
      {data && scenes.length === 0 && <p className="muted">볼 수 있는 대본이 없어요.</p>}
      {scenes.length > 0 && (
        <ol className="script-view-list">
          {scenes.map((s) => (
            <li key={s.n} className="script-view-item">
              <p className="script-view-label">
                {many && `${s.lecture}강 · `}장면 {s.n}{s.title ? ` · ${s.title}` : ''}
              </p>
              <p className="script-view-text">{cleanScript(s.script).trim() || '(대본 없음)'}</p>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}
