# 修改密码立即吊销全部既有登录态

登录态是无状态凭证（24 小时 JWT），天然无法吊销。但产品要求「修改密码成功后需重新登录验证」，即改密必须击穿无状态模型。决定：users 表新增 `pwd_changed_at TIMESTAMP`（默认当前时间），凭证签发时自带签发时刻（iat），每次鉴权比较签发时刻不早于 pwd_changed_at，早于该时刻的凭证一律视为过期；修改密码在同一事务内更新口令哈希与 pwd_changed_at。无需服务端会话存储或黑名单即可达成「改密即全部既有登录态失效」。

## Considered Options

- 改密后登录态保持至自然过期（否决：用户明确要求改密后重新登录验证新密码）
- 服务端会话表或凭证黑名单（否决：为单一吊销场景引入存储与逐请求校验成本）

## 后续修订（2026-12-20，核对代码）

- **pwd_changed_at 的「默认当前时间」** — _与正文有偏差_：该列为 `TIMESTAMP NOT NULL` 且**无数据库默认值**，注册时由 ORM 字段默认 `default_factory=utcnow_naive`（`models.py`）写入 naive UTC，改密时由接口显式更新。原因是全库时间约定——时间一律由应用层写 naive UTC，SQL 不用 `now()`；数据库服务器时区为 +08，`DEFAULT now()` 会与 JWT `iat` 的 UTC 相差 8 小时（见 ADR 0013）。鉴权比较口径为 `iat`（转 naive UTC）不早于 `pwd_changed_at`，与正文一致。
