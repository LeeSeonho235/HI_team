import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// 브라우저는 같은 출처(/api)만 부른다 → 서버 CORS 설정이 필요 없고 서버 포트를 밖에 열지 않아도 된다.
const API_TARGET = process.env.API_TARGET || 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    host: true, // 외부 접속 허용
    port: 3007,
    strictPort: true, // 3007이 사용 중이면 다른 포트로 밀리지 않고 에러 (--port 로 직접 바꿀 수 있다)
    proxy: {
      '/api': { target: API_TARGET, changeOrigin: false },
    },
  },
})
