import { defineStore } from 'pinia'

// 登录态：token + 用户信息持久化在 localStorage（24 小时由后端 JWT exp 控制）
export const useUserStore = defineStore('user', {
  state: () => ({
    token: localStorage.getItem('token') || '',
    profile: JSON.parse(localStorage.getItem('profile') || 'null'),
  }),
  getters: {
    isLoggedIn: (s) => !!s.token,
    isAdmin: (s) => s.profile?.role === 1,
  },
  actions: {
    setSession(token, profile) {
      this.token = token
      this.profile = profile
      localStorage.setItem('token', token)
      localStorage.setItem('profile', JSON.stringify(profile))
    },
    setProfile(profile) {
      this.profile = profile
      localStorage.setItem('profile', JSON.stringify(profile))
    },
    logout() {
      this.token = ''
      this.profile = null
      localStorage.removeItem('token')
      localStorage.removeItem('profile')
    },
  },
})
