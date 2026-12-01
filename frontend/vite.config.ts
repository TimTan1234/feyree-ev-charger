import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// 开发时把 /api 和 /ws 代理到 FastAPI（默认 127.0.0.1:8765，可用 VITE_BACKEND 覆盖）
const backend = process.env.VITE_BACKEND ?? 'http://127.0.0.1:8765'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: true, // 手机在同一局域网可直接访问 http://<电脑IP>:5173
    proxy: {
      '/api': backend,
      '/ws': { target: backend.replace(/^http/, 'ws'), ws: true },
    },
  },
  build: { target: 'es2022' },
})
