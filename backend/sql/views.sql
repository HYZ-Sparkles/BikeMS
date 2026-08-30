-- BikeDBMS views.sql
-- 5 个视图：用户统计 / 车辆汇总 / 每日统计 / 待处理故障 / 用户交易

-- ============================================================
-- 1. 用户骑行统计
-- 注：duration/fee 由时长当场计算，不冗余存储（满足 3NF）
-- ============================================================
CREATE OR REPLACE VIEW v_user_order_stats AS
SELECT
    o.user_id,
    u.username,
    COUNT(*)                                                  AS total_orders,
    COALESCE(SUM(EXTRACT(EPOCH FROM (o.end_time - o.start_time)) / 60), 0)::INTEGER
                                                               AS total_minutes,
    COALESCE(SUM(CEIL(EXTRACT(EPOCH FROM (o.end_time - o.start_time)) / 60.0 / 15.0)), 0)
                                                               AS total_fee
FROM orders o
JOIN users u ON o.user_id = u.user_id
WHERE o.status = 1 AND o.end_time IS NOT NULL
GROUP BY o.user_id, u.username;


-- ============================================================
-- 2. 车辆状态汇总
-- ============================================================
CREATE OR REPLACE VIEW v_bike_status_summary AS
SELECT status, COUNT(*) AS cnt
FROM bikes
GROUP BY status;


-- ============================================================
-- 3. 每日订单统计
-- ============================================================
CREATE OR REPLACE VIEW v_daily_order_stats AS
SELECT DATE(start_time) AS day,
       COUNT(*)          AS order_count,
       COUNT(DISTINCT user_id) AS active_users
FROM orders
GROUP BY DATE(start_time);


-- ============================================================
-- 4. 待处理故障列表（含车辆当前位置）
-- ============================================================
CREATE OR REPLACE VIEW v_pending_faults AS
SELECT f.report_id, f.bike_id, f.user_id, f.description,
       f.report_time, f.status, f.handle_time,
       b.current_x, b.current_y
FROM faults f
JOIN bikes  b ON f.bike_id = b.bike_id
WHERE f.status = 0;


-- ============================================================
-- 5. 用户交易记录（含用户名）
-- ============================================================
CREATE OR REPLACE VIEW v_user_transactions AS
SELECT t.trans_id, t.user_id, u.username,
       t.amount, t.type, t.related_id, t.create_time
FROM transactions t
JOIN users u ON t.user_id = u.user_id;
