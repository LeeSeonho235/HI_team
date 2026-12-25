import { JOB_UNAVAILABLE_HINTS, JOB_UNAVAILABLE_TITLE } from '../lib/format'

// 주소(#job=…)로 연 영상을 열 수 없을 때 (서버 404) 만들기 화면 대신 보여 주는 안내 (docs/visibility/README.md).
// 없는 영상과 볼 수 없는 영상(나만 보기로 바뀜, 다른 계정)이 같은 안내다. [첫 화면으로]는 App 의 startNew (로고와 같다)
export default function JobUnavailable({ onHome }) {
  return (
    <section className="panel job-unavailable" aria-labelledby="job-unavailable-title">
      <h2 id="job-unavailable-title" className="panel-title">{JOB_UNAVAILABLE_TITLE}</h2>
      {JOB_UNAVAILABLE_HINTS.map((line) => <p key={line} className="muted job-unavailable-text">{line}</p>)}
      <div className="actions">
        <button type="button" className="primary" onClick={onHome}>첫 화면으로</button>
      </div>
    </section>
  )
}
