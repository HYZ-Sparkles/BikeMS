<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'

import AppHeader from '../components/AppHeader.vue'
import { authApi } from '../api/auth'
import { useUserStore } from '../stores/user'
import { confirmRule, passwordRules } from '../utils/validation'

const user = useUserStore()
const router = useRouter()

onMounted(async () => {
  // 个人信息卡数据以服务端为准刷新
  const { data } = await authApi.profile()
  user.setProfile(data)
})

const profile = computed(() => user.profile)
const formatTime = (t) => (t ? String(t).replace('T', ' ').slice(0, 19) : '—')

const dialogVisible = ref(false)
const formRef = ref()
const form = reactive({ old_password: '', new_password: '', confirm: '' })
const loading = ref(false)

const rules = {
  old_password: [{ required: true, message: '请输入原密码', trigger: 'blur' }],
  new_password: passwordRules,
  confirm: confirmRule(() => form.new_password),
}

async function onChangePassword() {
  await formRef.value.validate()
  loading.value = true
  try {
    await authApi.changePassword({
      old_password: form.old_password,
      new_password: form.new_password,
    })
    dialogVisible.value = false
    ElMessage.success('密码修改成功，请重新登录')
    user.logout() // 改密后既有登录态立即失效（ADR 0007），须重新登录验证
    router.push({ name: 'login' })
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <el-container class="page">
    <AppHeader />
    <el-main class="main">
      <el-card class="profile-card" header="个人信息">
        <el-descriptions :column="2" border>
          <el-descriptions-item label="用户名">{{ profile?.username }}</el-descriptions-item>
          <el-descriptions-item label="角色">
            <el-tag :type="user.isAdmin ? 'danger' : 'primary'" size="small">
              {{ user.isAdmin ? '管理员' : '普通用户' }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item v-if="!user.isAdmin" label="余额（元）">
            {{ profile?.balance ?? '—' }}
          </el-descriptions-item>
          <el-descriptions-item v-if="!user.isAdmin" label="信用分">
            {{ profile?.credit ?? '—' }}
          </el-descriptions-item>
          <el-descriptions-item label="注册时间">
            {{ formatTime(profile?.created_at) }}
          </el-descriptions-item>
          <el-descriptions-item label="最近登录">
            {{ formatTime(profile?.last_login) }}
          </el-descriptions-item>
        </el-descriptions>
        <div class="actions">
          <el-button type="primary" @click="dialogVisible = true">修改密码</el-button>
        </div>
      </el-card>

      <el-dialog v-model="dialogVisible" title="修改密码" width="420px">
        <el-form ref="formRef" :model="form" :rules="rules" label-position="top">
          <el-form-item label="原密码" prop="old_password">
            <el-input v-model="form.old_password" type="password" show-password />
          </el-form-item>
          <el-form-item label="新密码" prop="new_password">
            <el-input v-model="form.new_password" type="password" show-password />
          </el-form-item>
          <el-form-item label="确认新密码" prop="confirm">
            <el-input v-model="form.confirm" type="password" show-password />
          </el-form-item>
        </el-form>
        <template #footer>
          <el-button @click="dialogVisible = false">取消</el-button>
          <el-button type="primary" :loading="loading" @click="onChangePassword">确认修改</el-button>
        </template>
      </el-dialog>
    </el-main>
  </el-container>
</template>

<style scoped>
.page {
  height: 100%;
}
.main {
  display: flex;
  justify-content: center;
  background: #f5f7fa;
}
.profile-card {
  width: 720px;
  height: fit-content;
}
.actions {
  margin-top: 16px;
}
</style>
