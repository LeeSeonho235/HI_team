import { Component } from 'react'

// 화면을 그리다 오류가 나면 흰 화면 대신 안내와 [새로고침]을 보여 준다 (오류 내용은 화면에 내지 않는다).
export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props)
    this.state = { failed: false }
  }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  componentDidCatch(error) {
    console.error(error) // 개발자 도구에만 남긴다
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <main className="app-crash" role="alert">
        <h1 className="panel-title">화면에 문제가 생겼어요</h1>
        <p className="muted">새로고침하면 다시 볼 수 있어요.</p>
        <p><button type="button" className="primary" onClick={() => window.location.reload()}>새로고침</button></p>
      </main>
    )
  }
}
