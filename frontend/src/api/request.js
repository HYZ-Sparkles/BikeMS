import axios from 'axios'
import { ElMessage } from 'element-plus'

import router from '../router'

// 统一 API 客户端：注入登录态、统一错误提示、401 自动回登录页
const request = axios.create({
  baseURL: '/api/v1',
  timeout: 15000,
})

request.interceptors.request.use((config) => {
  const token = localStorage.getItem('token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

function formatDetail(detail) {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail.map((d) => d?.msg ?? '').filter(Boolean).join('；')
  }
  return ''
}

request.interceptors.response.use(
  (resp) => resp,
  (error) => {
    const status = error.response?.status
    const detail = formatDetail(error.response?.data?.detail)
    if (status === 401) {
      // 统一清态（含 Pinia 内存态）并回登录页；延迟导入避免模块初始化环
      import('../stores/user').then(({ useUserStore }) => {
        useUserStore().logout()
        if (router.currentRoute.value.name !== 'login') {
          router.push({ name: 'login' })
        }
      })
    }
    // 轮询类请求传 config.silent：失败不弹错（否则后端抖动时按轮询频率刷屏），
    // 由调用方保留上次状态自愈；401 仍走上方统一处理
    if (!error.config?.silent) {
      ElMessage.error(detail || `请求失败（${status ?? '网络错误'}）`)
    }
    return Promise.reject(error)
  },
)

export default request
