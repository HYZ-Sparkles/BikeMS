-- BikeMS 统计视图：随工单逐步充实（11 运营总览/每日订单统计；13 用户骑行统计/车辆使用频率；
-- 08 待处理故障列表）。
-- 幂等：先 DROP 再 CREATE，可重复执行（测试基座每次会话都会整体重放）。
-- 视图只做聚合读模型，不改写业务规则；时间口径与业务表一致（naive UTC）。
-- 占位语句：纯注释脚本会触发 asyncpg execute 的 NoneType decode bug，保留一条真实语句
SELECT 1;

-- ============================================================
-- 工单 11：运营总览 / 每日订单统计 / 热力图数据源
-- ============================================================

-- 车辆四态分布：bikes 按 status 聚合计数。
-- 零值状态不在此补行（generate_series 会把四态枚举复制进视图，与 CHECK 约束
-- 形成两份会漂移的副本），由 API 层按固定四态补 0——状态枚举以 schema 为准。
DROP VIEW IF EXISTS v_bike_status_summary;

CREATE VIEW v_bike_status_summary AS
SELECT status,
       COUNT(*)::BIGINT AS count
FROM bikes
GROUP BY status;

-- 每日订单统计（读取时按 day 升序）：
-- 订单量按 orders.start_time::date 聚合；收入按消费流水（transactions.type=1）
-- 的 create_time::date 聚合取 -SUM(amount)。口径：收入 = 消费流水（异常订单
-- 后续结清产生的流水按结清日计入；充值 type=0 不计；免费骑行的 0 元流水计 0）。
-- 两侧聚合后 FULL OUTER JOIN 补零：只有订单没有消费（如免费骑行日）或只有
-- 消费没有订单（跨天结清）的日子都保留一行，COALESCE 补 0。
DROP VIEW IF EXISTS v_daily_stats;

CREATE VIEW v_daily_stats AS
WITH order_days AS (
    SELECT start_time::date AS day,
           COUNT(*)::BIGINT AS order_count
    FROM orders
    GROUP BY start_time::date
),
income_days AS (
    SELECT create_time::date AS day,
           -SUM(amount)      AS income
    FROM transactions
    WHERE type = 1
    GROUP BY create_time::date
)
SELECT COALESCE(o.day, i.day)            AS day,
       COALESCE(o.order_count, 0)::BIGINT AS order_count,
       COALESCE(i.income, 0)::NUMERIC(12, 2) AS income
FROM order_days o
FULL OUTER JOIN income_days i ON o.day = i.day;

-- ============================================================
-- 工单 13：用户骑行统计 / 车辆使用频率
-- ============================================================

-- 用户骑行统计：每用户一行（后台「用户/车辆统计」的数据源）。
-- 口径（ADR 0005：duration / fee 不落库，由时间戳与流水推导）：
--   total_rides        = 该用户全部订单数（进行中订单也计入——总次数是骑行行为计数，
--                        不做「是否骑完」的裁剪）；
--   total_duration_sec = 仅累计有结束时间的订单时长之和（进行中订单不计，避免时长随
--                        当前时刻持续跳动）；duration 不落库，由 end_time - start_time 推导；
--   total_distance_m   = orders.distance 之和（结算产物；未结算订单 distance 为空按 0 计）；
--   total_spent        = type=1 消费流水金额绝对值之和（amount 符号语义为负=消费，
--                        取 -SUM 转正便于展示；异常订单在挂起与结清阶段的消费流水均计入）；
--   无订单 / 无消费的用户不得丢行：LEFT JOIN + COALESCE 兜底为 0。
DROP VIEW IF EXISTS v_user_ride_stats;
CREATE VIEW v_user_ride_stats AS
SELECT
    u.user_id,
    u.username,
    COALESCE(o.total_rides, 0)                AS total_rides,
    COALESCE(o.total_duration_sec, 0)::BIGINT AS total_duration_sec,
    COALESCE(o.total_distance_m, 0)::BIGINT   AS total_distance_m,
    COALESCE(t.total_spent, 0)::NUMERIC(12, 2) AS total_spent
FROM users u
LEFT JOIN (
    SELECT
        user_id,
        COUNT(*)                                         AS total_rides,
        SUM(EXTRACT(EPOCH FROM (end_time - start_time))) AS total_duration_sec,
        SUM(COALESCE(distance, 0))                       AS total_distance_m
    FROM orders
    GROUP BY user_id
) o ON o.user_id = u.user_id
LEFT JOIN (
    SELECT user_id, -SUM(amount) AS total_spent
    FROM transactions
    WHERE type = 1
    GROUP BY user_id
) t ON t.user_id = u.user_id;

-- 车辆使用频率不建视图：total_rides 由关锁结算与历史导入（init_db）维护，
-- bikes 表本身就是使用频率的口径，直接查表排序即可，不再复制一份冗余聚合。
-- 参见 routers/admin.py 的 GET /admin/stats/bikes。

-- ============================================================
-- 工单 08：待处理故障列表（管理后台「故障处理」数据源）
-- ============================================================

-- 待处理报修（faults.status=0）联出报修人与车辆信息：详情弹窗所需字段一视齐全
-- （故障类型与描述、报修人、报修时间、车辆当前状态）。username 可空——报修人
-- 被删除后 FK SET NULL，故障历史照留（显示 '—'）。车辆信息只给状态：待处理报修
-- 对应车正常都处故障态（2），列出来是防御直插数据 / 报废后遗留的边缘情形。
DROP VIEW IF EXISTS v_pending_faults;

CREATE VIEW v_pending_faults AS
SELECT f.fault_id,
       f.bike_id,
       b.status    AS bike_status,
       u.username  AS username,
       f.fault_type,
       f.description,
       f.create_time
FROM faults f
JOIN bikes b ON b.bike_id = f.bike_id
LEFT JOIN users u ON u.user_id = f.user_id
WHERE f.status = 0;
