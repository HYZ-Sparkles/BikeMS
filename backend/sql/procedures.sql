-- BikeDBMS procedures.sql
-- 5 个存储过程 / 函数：
--   1. sp_user_recharge        - 用户充值
--   2. sp_get_nearby_bikes     - 附近车辆（球面距离，FUNCTION 返回 TABLE）
--   3. sp_start_order          - 开始骑行（含 trigger_before_order_insert 校验）
--   4. sp_end_order            - 结束骑行（费用由 trigger_after_order_complete 计算）
--   5. sp_get_heatmap_data     - 热力图聚合（FUNCTION 返回 TABLE）

-- ============================================================
-- 1. 用户充值
-- 入参: p_user_id, p_amount
-- 校验: amount ∈ (0, 10000]
-- 副作用: users.balance += p_amount；写一条 transactions(type=1)
-- ============================================================
CREATE OR REPLACE PROCEDURE sp_user_recharge(
    p_user_id INT,
    p_amount DECIMAL(10,2)
)
LANGUAGE plpgsql AS $$
BEGIN
    IF p_amount <= 0 OR p_amount > 10000 THEN
        RAISE EXCEPTION '充值金额必须在 (0, 10000] 区间';
    END IF;

    UPDATE users SET balance = balance + p_amount WHERE user_id = p_user_id;

    INSERT INTO transactions(user_id, amount, type)
    VALUES (p_user_id, p_amount, 1);  -- 1 = 充值
END;
$$;


-- ============================================================
-- 2. 附近车辆 (FUNCTION)
-- 入参: p_x 经度, p_y 纬度, p_radius_km 半径
-- 策略: 经纬度矩形粗筛（1度≈111km） + Haversine 精确距离
-- 返回: bike_id, current_x, current_y, status, distance_km
-- ============================================================
CREATE OR REPLACE FUNCTION sp_get_nearby_bikes(
    p_x DOUBLE PRECISION,
    p_y DOUBLE PRECISION,
    p_radius_km DOUBLE PRECISION DEFAULT 2.0
)
RETURNS TABLE (
    bike_id VARCHAR,
    current_x DOUBLE PRECISION,
    current_y DOUBLE PRECISION,
    status SMALLINT,
    distance_km DOUBLE PRECISION
)
LANGUAGE plpgsql AS $$
DECLARE
    deg DOUBLE PRECISION := p_radius_km / 111.0;  -- 球面粗筛范围（度）
BEGIN
    RETURN QUERY
    SELECT
        b.bike_id,
        b.current_x,
        b.current_y,
        b.status,
        (6371.0 * ACOS(LEAST(1.0, GREATEST(-1.0,
            COS(RADIANS(b.current_y)) * COS(RADIANS(p_y)) *
            COS(RADIANS(b.current_x) - RADIANS(p_x)) +
            SIN(RADIANS(b.current_y)) * SIN(RADIANS(p_y))
        ))))::DOUBLE PRECISION AS distance_km
    FROM bikes b
    WHERE b.status = 0
      AND b.current_x BETWEEN (p_x - deg) AND (p_x + deg)
      AND b.current_y BETWEEN (p_y - deg) AND (p_y + deg)
    ORDER BY distance_km
    LIMIT 50;
END;
$$;


-- ============================================================
-- 3. 开始骑行
-- 入参: p_user_id, p_bike_id, p_start_x, p_start_y
-- 出参: p_order_id
-- 副作用: 插入 orders(status=0)；bikes.status = 1（骑行中）
-- 说明: 余额与车辆状态校验由 trigger_before_order_insert 完成
-- ============================================================
CREATE OR REPLACE PROCEDURE sp_start_order(
    p_user_id INT,
    p_bike_id VARCHAR,
    p_start_x DOUBLE PRECISION,
    p_start_y DOUBLE PRECISION,
    OUT p_order_id VARCHAR
)
LANGUAGE plpgsql AS $$
BEGIN
    p_order_id := 'O_' || to_char(now(), 'YYYYMMDDHH24MISS')
                       || '_' || substr(md5(random()::text), 1, 16);

    INSERT INTO orders(order_id, user_id, bike_id, start_time, start_x, start_y, status)
    VALUES (p_order_id, p_user_id, p_bike_id, now(), p_start_x, p_start_y, 0);

    UPDATE bikes SET status = 1 WHERE bike_id = p_bike_id;
END;
$$;


-- ============================================================
-- 4. 结束骑行
-- 入参: p_order_id, p_end_x, p_end_y, p_fault_desc (可选)
-- 副作用:
--   orders.end_time/end_x/end_y/status=1 → 触发 trigger_after_order_complete（扣费/写流水/车辆复位）
--   若 p_fault_desc 非空 → INSERT faults → 触发 trigger_after_fault_report
-- ============================================================
CREATE OR REPLACE PROCEDURE sp_end_order(
    p_order_id VARCHAR,
    p_end_x DOUBLE PRECISION,
    p_end_y DOUBLE PRECISION,
    p_fault_desc VARCHAR DEFAULT NULL
)
LANGUAGE plpgsql AS $$
DECLARE
    v_user_id INT;
    v_bike_id VARCHAR;
BEGIN
    SELECT user_id, bike_id INTO v_user_id, v_bike_id
    FROM orders WHERE order_id = p_order_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION '订单不存在: %', p_order_id;
    END IF;

    -- 将订单 status 置 1 触发 trigger_after_order_complete
    UPDATE orders
    SET end_time = now(),
        end_x = p_end_x,
        end_y = p_end_y,
        status = 1
    WHERE order_id = p_order_id;

    -- 可选故障报修，触发 trigger_after_fault_report
    IF p_fault_desc IS NOT NULL THEN
        INSERT INTO faults(bike_id, user_id, description)
        VALUES (v_bike_id, v_user_id, p_fault_desc);
    END IF;
END;
$$;


-- ============================================================
-- 5. 热力图聚合 (FUNCTION)
-- 入参: p_date 日期, p_grid_size 网格大小（度，默认 0.01 ≈ 1.1km）
-- 返回: (grid_x, grid_y, order_count) 以 start_x/start_y 为中心聚合
-- ============================================================
CREATE OR REPLACE FUNCTION sp_get_heatmap_data(
    p_date DATE,
    p_grid_size DOUBLE PRECISION DEFAULT 0.01
)
RETURNS TABLE (
    grid_x DOUBLE PRECISION,
    grid_y DOUBLE PRECISION,
    order_count BIGINT
)
LANGUAGE plpgsql AS $$
BEGIN
    RETURN QUERY
    SELECT
        FLOOR(o.start_x / p_grid_size) * p_grid_size AS grid_x,
        FLOOR(o.start_y / p_grid_size) * p_grid_size AS grid_y,
        COUNT(*)::BIGINT AS order_count
    FROM orders o
    WHERE DATE(o.start_time) = p_date AND o.status = 1
    GROUP BY 1, 2;
END;
$$;
