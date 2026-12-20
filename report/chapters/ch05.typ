#import "../template.typ": three-line-table, code-block, cref

= 详细设计

== 数据库详细设计

=== DBMS 选型与物理类型设计

本系统选用 PostgreSQL 17.12#cref(6)，其原生支持部分唯一索引、`LATERAL` 横向连接、PL/pgSQL 触发器/过程及高并发 MVCC，并可平滑扩展 PostGIS#cref(7)。物理类型遵循四项准则：代理主键用 `BIGSERIAL`；金额用 `DECIMAL(10, 2)` 防浮点误差；小值域枚举用 `SMALLINT`；坐标用 `DOUBLE PRECISION`，业务时间统一用无时区 `TIMESTAMP`（naive UTC）。汇总如表 5-1 所示。

#figure(
  three-line-table(
    columns: (13%, 23%, 23%, 41%),
    align: (left + horizon, left + horizon, left + horizon, left + horizon),
    header: ([所属表], [字段分组], [物理数据类型], [约束与选型理由]),
    ([users], [user_id / username / password], [BIGSERIAL / VARCHAR(20/255)], [代理主键；唯一非空；兼容 bcrypt 哈希]),
    ([users], [balance / credit / role / 时间], [DECIMAL(10,2) / SMALLINT / TIMESTAMP], [防精度误差；省存储；naive UTC]),
    ([bikes], [bike_id / status / total_rides], [BIGSERIAL / SMALLINT / INTEGER], [主键；四态 CHECK；4 字节计次]),
    ([bikes], [current_x, y / 维护与录入时间], [DOUBLE PRECISION / TIMESTAMP], [GCJ-02 坐标可空，关锁时定格写入]),
    ([orders], [order_id / user_id / bike_id], [BIGSERIAL / BIGINT], [主键及外键，与主表严格一致]),
    ([orders], [status / distance / track], [SMALLINT / INTEGER / JSONB], [三态 CHECK；结算米数；轨迹 JSONB]),
    ([orders], [起终点坐标 / 起止时间], [DOUBLE PRECISION / TIMESTAMP], [起点与开锁时间非空，终点可空]),
    ([faults], [fault_id / bike_id / user_id], [BIGSERIAL / BIGINT], [主键及外键；user_id 可空支持 SET NULL]),
    ([faults], [fault_type / status / desc / 时间], [SMALLINT / VARCHAR(500) / TIMESTAMP], [故障四类与处理二态 CHECK]),
    ([transactions], [主键外键 / type / amount / 时间], [BIGSERIAL / SMALLINT / DECIMAL(10,2)], [收支符号 CHECK 约束；精确记账]),
  ),
  caption: [核心业务表物理数据类型与约束选型汇总表],
) <tab-phys-types>

=== 索引结构设计与查询路径分析

除主键索引外，系统围绕高频查询构建九个二级索引（含两个部分唯一索引），如表 5-2 所示。其中 `uq_orders_user_inprogress` 与 `uq_orders_bike_inprogress` 仅覆盖 `status = 0` 活跃行，在 10.2 万订单库中实测各仅占 16 kB（不足全表复合索引 0.4%），即可实现纯索引扫描与并发防重兜底。

#figure(
  three-line-table(
    columns: (27%, 12%, 23%, 12%, 26%),
    align: (left + horizon, left + horizon, left + horizon, right + horizon, left + horizon),
    header: ([索引名称], [所属表], [索引列与谓词], [实测体积], [服务查询与并发语义]),
    ([idx_bikes_status], [bikes], [(status)], [512 kB], [监控按状态筛选与轮询]),
    ([idx_bikes_current_xy], [bikes], [(current_x, current_y)], [3,064 kB], [附近正常车包围盒检索]),
    ([idx_orders_user_start], [orders], [(user_id, start_time)], [4,504 kB], [用户骑行历史倒序分页]),
    ([idx_orders_bike_start], [orders], [(bike_id, start_time)], [4,280 kB], [单车骑行历史倒序分页]),
    ([idx_orders_start_time], [orders], [(start_time)], [1,904 kB], [按日统计与热力图过滤]),
    ([uq_orders_user_inprogress], [orders], [UNIQUE(user_id) WHERE status=0], [16 kB], [防并发：同人至多一进行中单]),
    ([uq_orders_bike_inprogress], [orders], [UNIQUE(bike_id) WHERE status=0], [16 kB], [防并发：同车至多一进行中单]),
    ([idx_transactions_user_time], [transactions], [(user_id, create_time)], [16 kB], [个人与后台流水倒序分页]),
    ([idx_faults_status], [faults], [(status)], [8 kB], [待处理故障队列快速过滤]),
  ),
  caption: [数据库二级索引与部分唯一索引设计表],
) <tab-indexes>

=== 触发器、存储过程与视图设计

系统在库层沉淀三条触发器、九个过程/函数与四个只读统计视图，清单如表 5-3 所示。设计舍弃了原计划的关锁触发器，将四条结单路径统一收敛至 `end_ride` 函数复用行锁与原子扣款逻辑；用户流水与车辆使用频率直接查基表，避免冗余视图。

#figure(
  three-line-table(
    columns: (13%, 25%, 18%, 44%),
    align: (center + horizon, left + horizon, left + horizon, left + horizon),
    header: ([对象类别], [对象名称], [触发时机 / 参数], [核心职责与业务规则]),
    ([触发器], [trg_orders_before_insert], [BEFORE INSERT orders], [执行五项开锁校验，不满足抛中文 P0001 异常]),
    ([触发器], [trg_faults_after_insert], [AFTER INSERT faults], [车辆转故障（2）；报修人信用 +5（LEAST 封顶 200）]),
    ([触发器], [trg_faults_after_handle], [AFTER UPDATE faults], [WHEN 0→1 且时刻非空，故障车恢复正常并写维护时刻]),
    ([过程/函数], [recharge], [(user_id, amount, ts)], [校验正金额，原子加余额并记 type=0 充值流水]),
    ([过程/函数], [get_config], [(key) → INT], [按 sim_mode 取双值刻度；缺行回退默认值，未知键抛错]),
    ([过程/函数], [nearby_bikes], [(x, y, radius)], [包围盒粗滤加 Haversine 精算，升序返回最多 50 辆车]),
    ([过程/函数], [start_ride], [(uid, bid, x, y, ts)], [插 status=0 订单并置车为 1，由触发器与部分索引防重]),
    ([过程/函数], [geo_distance_m], [(x1, y1, x2, y2)], [IMMUTABLE 球面距离函数（R=6,371,000 m）]),
    ([过程/函数], [calc_ride_fee], [(start, end)], [全局计费唯一事实源，动态读取免费与计费单位]),
    ([过程/函数], [end_ride], [(oid, x, y, ts, auto)], [统一结算：FOR UPDATE、折线测距、扣款/异常、释放车辆]),
    ([过程/函数], [handle_fault], [(fid, action, ts)], [报修闭环：行锁后执行 scrap 报废或交触发器 repair 复位]),
    ([过程/函数], [heatmap_data], [(kind, start, end)], [按起/终点坐标保留 3 位小数（约 100 m 网格）计数聚合]),
    ([统计视图], [v_bike_status_summary], [只读聚合], [按 bikes.status 分组统计四态车辆数量]),
    ([统计视图], [v_daily_stats], [只读聚合], [订单量与消费流水按日聚合后 FULL OUTER JOIN 补零]),
    ([统计视图], [v_user_ride_stats], [只读聚合], [汇总每用户总次数、已结束时长、总里程与总消费]),
    ([统计视图], [v_pending_faults], [只读联查], [联查待处理报修的车辆状态与可空报修人用户名]),
  ),
  caption: [数据库触发器、存储过程/函数与统计视图清单],
) <tab-db-objects>

=== 并发控制、事务边界与时间约定

在默认 Read Committed 隔离级别下，系统以三道防线消除竞态：（1）开锁防重依靠部分唯一索引兜底 `23505`；（2）结算与报修处置在入口对目标行加 `FOR UPDATE` 行锁串行化并发请求；（3）扣款以 `UPDATE users SET balance = balance - v_fee WHERE user_id = ... AND balance >= v_fee` 原子完成检查与扣减，杜绝负余额。全库 SQL 严禁调用 `now()`，所有时间戳由应用层以 naive UTC 传入，消除东八区偏移并确保测试确定性。

== 应用系统详细设计

=== 核心业务状态机与时序设计

订单三态与车辆四态的协同转换如图 5-1 所示，余额不足时订单转异常挂起而车辆仍即时复位释放。骑行开锁、轨迹上报及手动/自动关锁结算的完整跨层交互时序如图 5-2 所示，关锁与附带报修共处同一数据库事务。

#figure(
  image("../assets/diagrams/fig5_1_state.svg", width: 93%),
  caption: [订单状态与车辆状态联动转换图],
) <fig-state>

#figure(
  image("../assets/diagrams/fig5_2_sequence.svg", width: 93%),
  caption: [骑行开锁、轨迹上报与关锁结算时序图],
) <fig-seq>

=== 关键接口详细设计

后端七个路由模块挂载于 `/api/v1`，共提供 32 个业务端点及 `/health` 探针；Pydantic 校验错误由框架默认返回 422，PostgreSQL 业务异常 `P0001` 按触发器或过程抛出的中文原因返回 400，并发重复开锁触发的部分唯一索引冲突 `23505` 译为 409 并按约束名给出提示。核心 API 清单如表 5-4 所示。

#figure(
  three-line-table(
    columns: (12%, 30%, 12%, 46%),
    align: (left + horizon, left + horizon, center + horizon, left + horizon),
    header: ([模块], [HTTP 方法与路径], [鉴权], [核心输入输出与业务说明]),
    ([auth], [POST /auth/register, /login], [公开], [注册写 bcrypt；登录签 24 h JWT]),
    ([auth], [GET /auth/profile; POST /auth/change-password], [登录用户], [查当前用户资料；改密同事务刷新 pwd_changed_at]),
    ([users], [POST /users/me/recharge; GET /users/me/transactions, /me/faults], [登录用户], [调用 recharge 入账；分页筛选个人流水与报修记录]),
    ([bikes], [GET /bikes/nearby, /bikes/{id}], [登录用户], [调用 nearby_bikes 升序返 ≤ 50 车；查车辆公开详情]),
    ([orders], [POST /orders/unlock, /{id}/track], [本人登录], [调用 start_ride 五项校验开锁；追加 JSONB 轨迹（上限 2,000）]),
    ([orders], [POST /orders/{id}/lock, /{id}/settle], [本人登录], [调用 end_ride 结算，lock 可同事务附带 fault 报修]),
    ([orders], [GET /orders/me/current, /me/last, /me/abnormal, /me/history, /{id}], [本人/管理员], [查进行中单、最近一单、异常单、分页历史及单单轨迹回放（/{id} 管理员亦可）]),
    ([sim], [GET /sim/status; POST /sim/toggle], [登录用户], [查询或翻转全局模拟开关并返回当前四项时间刻度]),
    ([stats], [GET /stats/overview, /daily, /heatmap], [管理员], [查运营总览、v_daily_stats 双轴及 heatmap_data 网格]),
    ([admin], [GET /admin/bikes/monitor, /admin/orders/ongoing; POST /admin/orders/{id}/force-end], [管理员], [LATERAL 全量监控与轮询、进行中订单列表及强制结束]),
    ([admin], [GET /admin/faults; POST /admin/faults/{id}/handle], [管理员], [待处理报修队列；repair / scrap 两种处置出口]),
    ([admin], [GET /admin/stats/users, /admin/stats/bikes], [管理员], [v_user_ride_stats 用户排行与车辆使用频率分页]),
    ([admin], [GET /admin/users/{id}/transactions, /admin/bikes/{id}/orders], [管理员], [任意用户流水分页对账；单车骑行历史分页]),
  ),
  caption: [核心 RESTful API 接口清单表（前缀 /api/v1）],
) <tab-api>

=== 核心算法与守护任务设计

（1）球面距离计算（Haversine 算法）。全链路距离计算均采用球面半正矢公式（地球半径 $R = 6,371,000 " m"$）：

$ d = 2 R arcsin sqrt(sin^2((Delta phi) / 2) + cos phi_1 cos phi_2 sin^2((Delta lambda) / 2)) $ <eq-haversine>

其中 $Delta phi = phi_2 - phi_1$、$Delta lambda = lambda_2 - lambda_1$ 为弧度制纬度与经度差。

（2）动态刻度分段计费算法。记有效时长 $Delta t = max(t_"end" - t_"start", 0)$（秒），动态免费窗 $T_"free" = "get_config"("free_duration")$、计费单位 $T_"unit" = "get_config"("billing_unit")$，费用 $F$（元）计算如下：

$ F(Delta t) = cases(0.00 & "if " Delta t <= T_"free", ceil(Delta t / T_"unit") times 1.00 & "if " Delta t > T_"free") $ <eq-fee>

（3）自动锁车累计锚点算法。模拟移动每秒上报约 10 m，相邻两点差永远小于 30 m 阈值。Watchdog 以开锁起点为初始锚点，遍历轨迹序列，仅当某点距当前锚点球面净位移 $d >= 30 " m"$ 时才更新锚点并重置静止计时；同时以 0.5 s 切片重读 `watchdog_interval`，使模式切换在 1 s 内生效。
