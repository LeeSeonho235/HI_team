import { useState } from 'react'
import { formatCounts, formatDuration } from '../lib/format'
import { lectureSubtitles } from '../lib/subtitles'
import SceneEditor from './SceneEditor'

// 결과 영역: 강의 목록, HTML5 video 재생, 요약. 예시(kind: example)는 웹이 만든 게 아니라는 배지를 반드시 붙인다.
// 문서로 만든 작업(flow: doc)은 만든 PPT 받기 링크와 그 흐름의 요약을 보여 준다.
// [대본 수정하기]는 이 자리를 페이지 폭의 대본 수정 화면(SceneEditor)으로 바꾼다. 고칠 수 있는지는 그 화면이 서버에 묻는다.
// 씬을 다시 만들면 onRefresh(작업 상태 다시 읽기)를 부르고, 영상 주소는 같으므로 ?v= 를 붙여 새 영상을 받는다.
export default function ResultPanel({ job, onNew, onRefresh }) {
  const [selected, setSelected] = useState(0)
  const [editing, setEditing] = useState(false)
  const [version, setVersion] = useState(0)
  const result = job.result
  const lectures = (result && result.lectures) || []
  const lecture = lectures[selected] || lectures[0]
  const isExample = job.kind === 'example'
  const isDoc = job.flow === 'doc'
  if (editing) {
    return (
      <SceneEditor
        jobId={job.job_id}
        onClose={() => setEditing(false)}
        onSaved={() => { setVersion((v) => v + 1); onRefresh() }}
      />
    )
  }
  const videoUrl = lecture && (version ? `${lecture.video_url}?v=${version}` : lecture.video_url)
  const subs = lectureSubtitles(result, lecture, version) // 자막 파일이 있을 때만 (없으면 null 이라 화면이 그대로)

  return (
    <section className="panel" aria-labelledby="result-title">
      <h2 id="result-title" className="panel-title">{job.name || '결과'}</h2>
      {isExample && (
        <p>
          <span className="badge">예시 결과 · 웹이 만든 것이 아님 (진짜 음성, 미리 만든 영상)</span>
        </p>
      )}

      {!lecture && <p className="muted">재생할 강의가 없습니다</p>}
      {lecture && (
        <>
          <div className="lecture-list" role="group" aria-label="강의 목록">
            {lectures.map((lec, i) => (
              <button key={lec.n} type="button" aria-pressed={lec === lecture} onClick={() => setSelected(i)}>
                {lec.n}강 · {formatDuration(lec.duration_sec)} · 씬 {lec.scene_count}개
                {lec.sections && lec.sections.length > 0 && <span className="muted"> · {lec.sections.join(' / ')}</span>}
              </button>
            ))}
          </div>
          <video key={videoUrl} className="video" controls preload="metadata" src={videoUrl}>
            {subs && subs.trackUrl && <track kind="subtitles" srcLang="ko" label="한국어" src={subs.trackUrl} default />}
            이 브라우저는 영상 재생을 지원하지 않습니다.
          </video>
          {subs && (
            <p className="row subtitles-files">
              <a className="button-link" href={subs.vttUrl} download>자막 받기 .vtt</a>
              <a className="button-link" href={subs.srtUrl} download>.srt</a>
            </p>
          )}
        </>
      )}

      {result && isDoc && result.pptx && (
        <p className="row">
          <a className="button-link" href={result.pptx.url} download>PPT 받기 (슬라이드 {result.pptx.slides}장)</a>
        </p>
      )}

      {result && isDoc && (
        <dl className="summary">
          <dt>핵심 내용</dt><dd>{result.point_count}개 → 씬 {result.scene_count}개</dd>
          <dt>경고</dt><dd>{result.warning_count}개</dd>
          <dt>템플릿</dt><dd>{formatCounts(result.templates)}</dd>
          <dt>총 길이</dt><dd>{formatDuration(result.total_duration_sec)}</dd>
        </dl>
      )}

      {result && !isDoc && (
        <dl className="summary">
          <dt>슬라이드</dt><dd>{result.slide_count}장 (건너뛴 슬라이드 {result.skipped_slides}장)</dd>
          <dt>경고</dt><dd>{result.warning_count}개</dd>
          <dt>템플릿</dt><dd>{formatCounts(result.templates)}</dd>
          <dt>테마 색</dt><dd>{result.themes ? Object.keys(result.themes).length : 0}개</dd>
          <dt>총 길이</dt><dd>{formatDuration(result.total_duration_sec)}</dd>
        </dl>
      )}

      <p className="row">
        {!isExample && lecture && <button type="button" onClick={() => setEditing(true)}>대본 수정하기</button>}
        <button type="button" className="primary" onClick={onNew}>새로 만들기</button>
      </p>
    </section>
  )
}
