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
  <div class="login-page">
    <el-card class="login-card">
      <template #header>
        <div class="card-title">BikeMS 共享单车管理系统</div>
      </template>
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
  display: flex;
  align-items: center;
  justify-content: center;
  background: linear-gradient(135deg, #e8f1ff 0%, #f5f7fa 100%);
}
.login-card {
  width: 400px;
}
.card-title {
  font-size: 18px;
  font-weight: 700;
  text-align: center;
}
.submit {
  width: 100%;
}
</style>
