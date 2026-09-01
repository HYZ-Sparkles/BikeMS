import request from './request'

// 认证接口（工单 01）：注册 / 登录 / 个人信息 / 修改密码
export const authApi = {
  register(data) {
    return request.post('/auth/register', data)
  },
  login(data) {
    return request.post('/auth/login', data)
  },
  profile() {
    return request.get('/auth/profile')
  },
  changePassword(data) {
    return request.post('/auth/change-password', data)
  },
}
