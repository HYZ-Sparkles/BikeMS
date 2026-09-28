<script setup>
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'

import { authApi } from '../api/auth'
import { useUserStore } from '../stores/user'
import { confirmRule, passwordRules, usernameRules } from '../utils/validation'

const router = useRouter()
const user = useUserStore()
const activeTab = ref('login')

const loginForm = reactive({ username: '', password: '' })
const registerForm = reactive({ username: '', password: '', confirm: '' })
const loginFormRef = ref()
const registerFormRef = ref()
const loading = ref(false)
const confirmRules = confirmRule(() => registerForm.password)

async function afterLogin(username, password) {
  const { data: tokenResp } = await authApi.login({ username, password })
  // 先落 token 再取个人信息：profile 的请求头来自 localStorage，
  // 若顺序颠倒，全新浏览器（无残留 token）会在这一步 401 被弹回登录页
  user.setSession(tokenResp.access_token, null)
  const { data: profile } = await authApi.profile()
  user.setProfile(profile)
  ElMessage.success(`欢迎，${profile.username}`)
  router.push(profile.role === 1 ? '/admin' : '/ride')
}

async function onLogin() {
  await loginFormRef.value.validate()
  loading.value = true
  try {
    await afterLogin(loginForm.username, loginForm.password)
  } finally {
    loading.value = false
  }
}

async function onRegister() {
  await registerFormRef.value.validate()
  loading.value = true
  try {
    await authApi.register({
      username: registerForm.username,
      password: registerForm.password,
    })
    ElMessage.success('注册成功，已自动登录')
    await afterLogin(registerForm.username, registerForm.password)
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <!-- Cowboy hero 模式（DESIGN.md）：眉题 + 大标题 + 白卡表单，居中单列；
       表单逻辑与校验规则不动，只重排视觉结构 -->
  <div class="login-page">
    <div class="login-hero">
      <div class="overline rise-in">BikeMS · 共享单车管理系统</div>
      <h1 class="headline rise-in" style="animation-delay: 70ms">城市骑行，一触即达</h1>
      <p class="sub rise-in" style="animation-delay: 140ms">登录或注册，从附近的单车开始你的行程</p>
    </div>
    <el-card class="login-card rise-in" style="animation-delay: 210ms">
      <el-tabs v-model="activeTab" stretch>
        <el-tab-pane label="登录" name="login">
          <el-form ref="loginFormRef" :model="loginForm" label-position="top" @keyup.enter="onLogin">
            <el-form-item label="用户名" prop="username" :rules="usernameRules">
              <el-input v-model="loginForm.username" placeholder="3~20 个字符" />
            </el-form-item>
            <el-form-item label="密码" prop="password" :rules="passwordRules">
              <el-input v-model="loginForm.password" type="password" show-password />
            </el-form-item>
            <el-button type="primary" class="submit" :loading="loading" @click="onLogin">
              登录
            </el-button>
          </el-form>
        </el-tab-pane>
        <el-tab-pane label="注册（仅普通用户）" name="register">
          <el-form ref="registerFormRef" :model="registerForm" label-position="top">
            <el-form-item label="用户名" prop="username" :rules="usernameRules">
              <el-input v-model="registerForm.username" placeholder="3~20 个字符" />
            </el-form-item>
            <el-form-item label="密码" prop="password" :rules="passwordRules">
              <el-input v-model="registerForm.password" type="password" show-password />
            </el-form-item>
            <el-form-item label="确认密码" prop="confirm" :rules="confirmRules">              <el-input v-model="registerForm.confirm" type="password" show-password />
            </el-form-item>
            <el-button type="primary" class="submit" :loading="loading" @click="onRegister">
              注册并登录
            </el-button>
          </el-form>
        </el-tab-pane>
      </el-tabs>
    </el-card>
  </div>
</template>

<style scoped>
.login-page {
  height: 100%;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 24px;
  /* 暖白底 + 顶部蜜桃色柔光：Cowboy 奶油渐变面板的克制近似 */
  background:
    radial-gradient(900px 480px at 50% -8%, rgba(238, 210, 172, 0.5), transparent 70%),
    #f6f5f2;
}
.login-hero {
  text-align: center;
  margin-bottom: 28px;
}
.login-hero .overline {
  font-size: 12px;
  letter-spacing: 0.14em;
  color: var(--el-text-color-secondary);
}
.login-hero .headline {
  margin: 10px 0 0;
  font-size: clamp(34px, 5vw, 52px);
  line-height: 1.08;
  color: var(--el-text-color-primary);
}
.login-hero .sub {
  margin: 12px 0 0;
  font-size: 14px;
  color: var(--el-text-color-secondary);
}
.login-card {
  width: 400px;
  max-width: 100%;
  border: none;
  border-radius: 16px;
  box-shadow: 0 16px 48px rgba(29, 29, 29, 0.09);
}
.submit {
  width: 100%;
  margin-top: 4px;
}
</style>
