import { createRouter, createWebHistory } from 'vue-router'

import { useUserStore } from '../stores/user'
import LoginView from '../views/LoginView.vue'

// 角色路由：普通用户 → 地图骑行；管理员 → 管理后台（README·身份认证）
const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/',
      redirect: () => {
        const user = useUserStore()
        if (!user.isLoggedIn) return '/login'
        return user.isAdmin ? '/admin' : '/ride'
      },
    },
    { path: '/login', name: 'login', component: LoginView, meta: { guest: true } },
    {
      path: '/ride',
      name: 'ride',
      component: () => import('../views/RideView.vue'),
      meta: { auth: true },
    },
    {
      path: '/admin',
      name: 'admin',
      component: () => import('../views/AdminView.vue'),
      meta: { auth: true, admin: true },
    },
    {
      path: '/me',
      name: 'me',
      component: () => import('../views/ProfileView.vue'),
      meta: { auth: true },
    },
  ],
})

router.beforeEach((to) => {
  const user = useUserStore()
  if (to.meta.auth && !user.isLoggedIn) {
    return { name: 'login' }
  }
  if (to.meta.admin && !user.isAdmin) {
    return { name: 'ride' }
  }
  if (to.meta.guest && user.isLoggedIn) {
    return user.isAdmin ? '/admin' : '/ride'
  }
  return true
})

export default router
