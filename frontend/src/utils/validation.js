// 共享表单校验规则（与后端 schemas.py 的 3~20 / ≥6 边界保持一致）
export const usernameRules = [
  { required: true, message: '请输入用户名', trigger: 'blur' },
  { min: 3, max: 20, message: '用户名须 3~20 个字符', trigger: 'blur' },
]

export const passwordRules = [
  { required: true, message: '请输入密码', trigger: 'blur' },
  { min: 6, message: '密码至少 6 位', trigger: 'blur' },
]

export function confirmRule(getPassword, message = '两次输入的密码不一致') {
  return [
    { required: true, message: '请再次输入密码', trigger: 'blur' },
    {
      validator: (_, value, callback) => {
        if (value !== getPassword()) {
          callback(new Error(message))
        } else {
          callback()
        }
      },
      trigger: 'blur',
    },
  ]
}
