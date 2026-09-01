import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

// 开发代理：前端 5173 → 后端 8000
export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
})
