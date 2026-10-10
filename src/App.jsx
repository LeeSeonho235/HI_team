import { useState } from 'react'
import './App.css'
import { MOCK_SLIDES } from './mockData'

// 화면 상태: input → preview → final (Wireframe.md 화면 1~3)
function App() {
  const [screen, setScreen] = useState('input')
  const [projectName, setProjectName] = useState('새 영상')
  const [prompt, setPrompt] = useState('')
  const [fileName, setFileName] = useState('')
  const [slides, setSlides] = useState([])
  const [index, setIndex] = useState(0)
  const [extraRequest, setExtraRequest] = useState('')
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')

  function handleFile(e) {
    const file = e.target.files[0]
    setFileName(file ? file.name : '')
  }

  function handleGenerate() {
    if (!fileName) {
      setError('소개 자료를 먼저 첨부해 주세요.')
      return
    }
    if (!prompt.trim()) {
      setError('프롬프트를 입력해 주세요.')
      return
    }
    setError('')
    setSlides(MOCK_SLIDES)
    setIndex(0)
    setStatus('슬라이드·대본 생성 완료 (목업)')
    setScreen('preview')
  }

  function handleScriptChange(value) {
    setSlides((prev) =>
      prev.map((s, i) => (i === index ? { ...s, script: value } : s)),
    )
  }

  function handleApply() {
    if (!extraRequest.trim()) return
    setStatus(`추가 요청 반영 (목업): ${extraRequest.trim()}`)
    setExtraRequest('')
  }

  function handleDiagnose() {
    setStatus('자가진단 (목업): 슬라이드별 자료 근거 표시 예정')
  }

  function handleFinalize() {
    setStatus('영상 합성 완료 (목업)')
    setScreen('final')
  }

  function handleNew() {
    setScreen('input')
    setProjectName('새 영상')
    setPrompt('')
    setFileName('')
    setSlides([])
    setIndex(0)
    setExtraRequest('')
    setStatus('')
    setError('')
  }

  const current = slides[index]

  return (
    <div className="app">
      <header className="app-header">
        <input
          className="project-name"
          value={projectName}
          onChange={(e) => setProjectName(e.target.value)}
          aria-label="프로젝트 이름"
        />
        <button type="button" onClick={handleNew}>
          새 영상
        </button>
      </header>

      {status && <p className="status">{status}</p>}
      {error && <p className="error">{error}</p>}

      {screen === 'input' && (
        <section className="screen-input">
          <p>소개 자료를 넣고 요청을 적어 주세요</p>
          <div className="chat-box">
            <label className="attach-button">
              +
              <input type="file" hidden onChange={handleFile} />
            </label>
            <input
              type="text"
              placeholder="프롬프트를 입력하세요..."
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
            />
            <button type="button" onClick={handleGenerate}>
              생성
            </button>
          </div>
          {fileName && (
            <p>
              첨부된 자료: {fileName}{' '}
              <button type="button" onClick={() => setFileName('')}>
                x
              </button>
            </p>
          )}
        </section>
      )}

      {screen === 'preview' && current && (
        <section className="screen-preview">
          <div className="preview-main">
            <div className="slide">
              <h2>{current.title}</h2>
              <p>
                {index + 1} / {slides.length}
              </p>
            </div>
            <aside className="script">
              <h3>대본</h3>
              <textarea
                value={current.script}
                onChange={(e) => handleScriptChange(e.target.value)}
              />
            </aside>
          </div>
          <div className="slide-nav">
            <button
              type="button"
              disabled={index === 0}
              onClick={() => setIndex(index - 1)}
            >
              이전
            </button>
            <button type="button">해당</button>
            <button
              type="button"
              disabled={index === slides.length - 1}
              onClick={() => setIndex(index + 1)}
            >
              다음
            </button>
          </div>
          <div className="request-row">
            <button type="button" onClick={handleDiagnose}>
              자가진단
            </button>
            <input
              type="text"
              placeholder="추가 요청 입력란"
              value={extraRequest}
              onChange={(e) => setExtraRequest(e.target.value)}
            />
            <button type="button" onClick={handleApply}>
              반영
            </button>
          </div>
          <button type="button" className="primary" onClick={handleFinalize}>
            최종 만들기
          </button>
        </section>
      )}

      {screen === 'final' && (
        <section className="screen-final">
          <div className="video-box">영상 재생 영역 (목업)</div>
          <div className="final-actions">
            <button type="button">다운로드</button>
            <button type="button" onClick={() => setScreen('preview')}>
              다시 수정하기
            </button>
          </div>
        </section>
      )}
    </div>
  )
}

export default App
