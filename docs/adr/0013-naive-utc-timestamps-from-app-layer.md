# 全库时间戳由应用层写 naive UTC，SQL 不调用 now()

> 补录（2026-12-20）：约定在设计定稿时确立（`schema.sql` 列注释、`backend/README.md`、`timeutil.py` 文档串），当时未单独成文。

数据库服务器时区为 Asia/Shanghai（+08），而登录态凭证的签发时刻 JWT `iat` 是 UTC：时间列若依赖 `DEFAULT now()`，`pwd_changed_at` 与 `iat` 就相差 8 小时，改密失效判断以及「今日订单」这类按日边界全部漂移。决定：时间列一律 `TIMESTAMP`（无时区）存 naive UTC，由应用层 `timeutil.utcnow_naive()` 生成后作为参数传入——存储过程的 `p_*_time` 参数同理；表结构不给时间默认值（ORM 默认值同样取 `utcnow_naive`），SQL 中不调用 `now()` / `CURRENT_TIMESTAMP`；历史导入把 CSV 的 +08 本地时间减 8 小时入库。

## Considered Options

- `TIMESTAMPTZ` + 数据库默认 `now()`（否决：能表示正确瞬时，但 DB 生成与应用传入的时刻混用，测试无法确定性地构造「60 秒 / 61 秒」这类计费边界）
- 把服务器时区设为 UTC（否决：正确性寄托在部署环境上，换一台机器就复发）

## Consequences

- 库内时间与 `iat`（转 naive UTC 后）直接可比，改密失效判断无需时区换算。
- 测试可回拨 `start_time` 构造任意时长，计费与自动锁车断言是确定的。
- 新增写入路径必须显式传时间，漏传会因 NOT NULL 直接失败——这是有意的强制，不要「修」成给列加默认值。
