// 예시 결과 영역: 관리자가 서버에 등록한 미리 만든 영상(진짜 음성). 웹이 만든 것이 아니다.
export default function ExamplesPanel({ examples, selectedId, onSelect }) {
  return (
    <section className="panel" aria-labelledby="examples-title">
      <h2 id="examples-title" className="panel-title">예시 결과 (진짜 음성, 미리 만든 영상)</h2>
      {examples.length === 0 ? (
        <p className="muted">등록된 예시가 없습니다</p>
      ) : (
        <ul className="item-list">
          {examples.map((ex) => (
            <li key={ex.job_id} className="row">
              <button type="button" aria-pressed={ex.job_id === selectedId} onClick={() => onSelect(ex.job_id)}>
                {ex.name}
              </button>
              <span className="badge">예시 · 웹이 만든 것이 아님</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
