import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
  server: {
    host: true, // 외부 접속 허용
    port: 3007,
    strictPort: true, // 3007이 사용 중이면 다른 포트로 밀리지 않고 에러
  },
})
