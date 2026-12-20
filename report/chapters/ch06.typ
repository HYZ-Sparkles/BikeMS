#import "../template.typ": three-line-table, code-block, ui-shot, cref

= 数据库建立、应用系统实现与功能调试

== 数据库初始化与历史数据清洗导入

一键初始化脚本 `backend/scripts/init_db.py` 按三阶段幂等建库：（1）依次执行 `schema.sql`、`seed.sql`、`triggers.sql`、`procedures.sql` 与 `views.sql` 重建全部对象；（2）以标准库 `csv` 流式读入 102,361 行上海摩拜采样数据，剔除哨兵终点 $(120.487, 31.477) plus.minus 0.01 degree$ 附近的 4 行与直线速度超 35 km/h 的 5 行（重叠 3 行，净丢 6 行），有效入库 102,355 条历史订单并派生 16,887 名用户与 79,060 辆单车；（3）注册管理员账号。

为兼顾导入效率与数据一致，流水线实施了四项优化：① 时间统一减 8 h 转 naive UTC；② 派生用户共用单个随机不可知口令的 bcrypt 哈希，避免万级重复哈希；③ 车辆位置取该车 `(end_time, order_id)` 最大单终点，`distance` 按式 `(5-1)` 回填；④ 导入前临时禁用 `trg_orders_before_insert`（无超级用户权限时自动降级为 `ALTER TABLE orders DISABLE TRIGGER`），借 `asyncpg.copy_records_to_table` 二进制 COPY 写入后调用 `setval()` 推进序列并恢复触发器。全流程实测耗时约 4 s。

== 后端核心模块实现

（1）配置单例与异步连接工厂。`config.py` 通过 `pydantic-settings` 强校验 `.env` 必填项；`database.py` 指定 `poolclass=NullPool` 免疫测试跨事件循环连接冲突，核心代码如下：

#code-block(lang: "python", "class Settings(BaseSettings):
    database_url: str
    jwt_secret: str
    jwt_algorithm: str = \"HS256\"
    jwt_expire_minutes: int = 1440
    model_config = SettingsConfigDict(
        env_file=(_REPO_ROOT / \".env\", \".env\"),
        env_file_encoding=\"utf-8\",
        case_sensitive=False,
        extra=\"ignore\",
    )

settings = get_settings()

engine = create_async_engine(
    settings.database_url,
    echo=False,
    poolclass=NullPool,
)
AsyncSessionLocal = async_sessionmaker(
    engine, class_=AsyncSession,
    expire_on_commit=False, autoflush=False,
)")

（2）核心库内结算函数。`calc_ride_fee` 与 `end_ride` 固化计费规则与行锁原子扣款，核心 SQL 如下：

#code-block(lang: "sql", "CREATE FUNCTION calc_ride_fee(p_start TIMESTAMP, p_end TIMESTAMP)
RETURNS NUMERIC(10, 2) LANGUAGE plpgsql STABLE AS $$
DECLARE v_sec NUMERIC;
BEGIN
    v_sec := GREATEST(EXTRACT(EPOCH FROM (p_end - p_start)), 0);
    IF v_sec <= get_config('free_duration') THEN
        RETURN 0.00;
    END IF;
    RETURN CEIL(v_sec / get_config('billing_unit')) * 1.00;
END;
$$;

-- end_ride 内核心并发防线：行锁 + 原子扣款
SELECT * INTO v_order FROM orders
 WHERE order_id = p_order_id FOR UPDATE;
UPDATE users SET balance = balance - v_fee
 WHERE user_id = v_order.user_id AND balance >= v_fee;
v_paid := FOUND;")

（3）全量车辆监控查询。`GET /api/v1/admin/bikes/monitor` 使用带 `b.status = 1` 谓词的 `LEFT JOIN LATERAL`：非骑行车不读取订单堆表（LATERAL 子查询仅探测进行中订单的部分唯一索引），骑行中车辆经该索引提取 JSONB 轨迹尾点 `track -> -1`，仅返回编号、状态与坐标四列以压减传输体积。

== 前端交互与全局模拟模式实现

前端基于 Vue 3、Vite、Element Plus、Pinia 与高德地图 JS API 构建，采用近黑主色与暖白页底设计，过渡动效控制在 150～320 ms，并以 `<KeepAlive>` 维持骑行上报定时器不中断；管理后台借 ECharts 6 与点聚合插件呈现双轴图、百米热力图与 7.9 万辆单车分布。全局模拟模式仅参数化四项时间刻度，前端路网模拟移动仅负责产生上报点，后端不区分来源，确保演示完整走通真实计费与锁车闭环。

== 系统运行界面与功能调试结果

本地完整部署后对六大界面完成端到端联调。图 6-1 展示了系统登录注册入口（左）与地图骑行及模拟移动界面（右），右侧顶部提示演示刻度已全局生效，地图沿规划路网绘制蓝线，卡片实时刷新已骑时长（`01:02`）、估算费用（`3 元`）与轨迹点数（`62`）。

#figure(
  grid(
    columns: (1fr, 1fr),
    gutter: 8pt,
    ui-shot("assets/screenshots/ui_login.png", width: 100%),
    ui-shot("assets/screenshots/ui_ride_sim.png", width: 100%),
  ),
  caption: [系统登录入口（左）与地图骑行及模拟移动界面（右）],
) <fig-ui-1>

图 6-2 展示了订单 `#1807870` 历史轨迹回放弹窗（左，显示里程 `433 m` 与实付 `3.00 元`）及管理后台运营总览界面（右，实时汇总 `16,889` 用户、`79,060` 车辆与 `102,361` 订单——含联调期间注册的 2 个账号与 6 笔演示订单——及每日双轴图）。

#figure(
  grid(
    columns: (1fr, 1fr),
    gutter: 8pt,
    ui-shot("assets/screenshots/ui_track_replay.png", width: 100%),
    ui-shot("assets/screenshots/ui_admin_overview.png", width: 100%),
  ),
  caption: [订单轨迹回放弹窗（左）与管理后台运营总览界面（右）],
) <fig-ui-2>

图 6-3 展示了基于 `heatmap_data` 渲染的上海骑行热力图（左）与全量 79,060 辆单车点聚合监控界面（右），支持四态筛选与骑行中点位增量轮询。

#figure(
  grid(
    columns: (1fr, 1fr),
    gutter: 8pt,
    ui-shot("assets/screenshots/ui_heatmap.png", width: 100%),
    ui-shot("assets/screenshots/ui_monitor.png", width: 100%),
  ),
  caption: [管理后台骑行热力图（左）与全量车辆点聚合监控界面（右）],
) <fig-ui-3>

联调与验收阶段处理的典型问题如下：（1）时间口径。原型阶段表结构使用 `DEFAULT CURRENT_TIMESTAMP`，受数据库服务器 +08 时区影响会与 JWT 的 UTC 时刻产生 8 h 偏差，设计定稿时统一改为应用层写入 naive UTC，全库 SQL 不再调用 `now()`（ADR 0013）；（2）导入期触发器禁用。非超级用户执行 `SET session_replication_role` 报权限不足，`initdb` 引入 `ALTER TABLE ... DISABLE TRIGGER` 自动降级（ADR 0012）；（3）热力图渲染。GUI 验收发现缩放层级较小时约 100 m 原始网格叠加过饱和，高德热力图高值回绕出现「蓝洞」，改为前端按缩放层级先合并为粗网格，并估算局部叠加峰值作为热力图 `max`；（4）监控地图刷新并发。60 s 全量兜底刷新与 4 s 增量轮询可能并发重聚类，引入 `refreshing` 互斥；模拟移动到达后「终点」标记残留，改为由引擎状态 `watch` 派生标记的设定与清除。
