import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

// 开发代理：前端 5173 → 后端 8000
export default defineConfig({
  plugins: [vue()],
  // 读取仓库根 .env 的高德 Key（AMAP_ 前缀暴露给 import.meta.env，见根 .env）
  envDir: '..',
  envPrefix: ['VITE_', 'AMAP_'],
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
