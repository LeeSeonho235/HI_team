import { createReadStream, readdirSync, readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// 브라우저는 같은 출처(/api)만 부른다 → 서버 CORS 설정이 필요 없고 서버 포트를 밖에 열지 않아도 된다.
const API_TARGET = process.env.API_TARGET || 'http://127.0.0.1:8000'

// 화면 배치 편집 화면은 렌더러의 Scene(renderer/src)을 @remotion/player 로 그대로 띄운다.
// 렌더러 글꼴은 staticFile("fonts/…") = 주소 /fonts/… 로 부르므로, 개발 서버는 renderer/public/fonts 에서 내주고 빌드는 dist/fonts 로 복사한다 (Pretendard, OFL).
const FONT_DIR = resolve('renderer/public/fonts')
const rendererFonts = () => ({
  name: 'renderer-fonts',
  configureServer(server) {
    server.middlewares.use('/fonts', (req, res, next) => {
      const name = decodeURIComponent((req.url || '').split('?')[0]).replace(/^\//, '')
      if (!/^[\w.-]+\.woff2$/.test(name)) return next()
      res.setHeader('Content-Type', 'font/woff2')
      createReadStream(join(FONT_DIR, name)).on('error', () => next()).pipe(res)
    })
  },
  generateBundle() {
    for (const name of readdirSync(FONT_DIR).filter((f) => f.endsWith('.woff2'))) {
      this.emitFile({ type: 'asset', fileName: `fonts/${name}`, source: readFileSync(join(FONT_DIR, name)) })
    }
  },
})

export default defineConfig({
  plugins: [react(), rendererFonts()],
  resolve: {
    // renderer/src 파일이 renderer/node_modules 의 React·Remotion 을 따로 읽지 않게 한 벌만 쓴다 (두 벌이면 화면이 뜨지 않는다)
    dedupe: ['react', 'react-dom', 'remotion', '@remotion/fonts', '@remotion/player'],
  },
  server: {
    host: true, // 외부 접속 허용
    port: 3007,
    strictPort: true, // 3007이 사용 중이면 다른 포트로 밀리지 않고 에러 (--port 로 직접 바꿀 수 있다)
    proxy: {
      '/api': { target: API_TARGET, changeOrigin: false },
    },
  },
})
