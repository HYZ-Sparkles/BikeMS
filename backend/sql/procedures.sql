-- BikeMS 存储过程：随工单逐步充实（02 充值；04 get_config）。
-- 铁律：业务时间由应用层传 naive UTC（数据库服务器时区 +08，禁止在 SQL 里用 now()）。
-- 幂等：先 DROP 再 CREATE，可重复执行（测试基座每次会话都会整体重放）。

-- 充值（模拟支付、即时到账）：余额入账并记一笔充值流水（type=0、amount 为正）。
-- 扣费不在此过程——消费流水由关锁结算触发器负责。
DROP PROCEDURE IF EXISTS recharge(BIGINT, NUMERIC, TIMESTAMP);

CREATE PROCEDURE recharge(p_user_id BIGINT, p_amount NUMERIC, p_create_time TIMESTAMP)
LANGUAGE plpgsql
AS $$
BEGIN
    -- 充值语义即入账，非正金额没有意义，直接拒绝
    IF p_amount <= 0 THEN
        RAISE EXCEPTION '充值金额必须为正';
    END IF;

    UPDATE users
       SET balance = balance + p_amount
     WHERE user_id = p_user_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION '用户不存在';
    END IF;

    -- 余额 CHECK (balance >= 0) 无需过程关心：充值恒为正数，约束只防扣费侧
    INSERT INTO transactions (user_id, type, amount, related_id, create_time)
    VALUES (p_user_id, 0, p_amount, NULL, p_create_time);
END;
$$;

-- 读取当前生效的业务时间刻度（ADR 0008）：按 app_state.sim_mode 在
-- app_config 的双值中取一。触发器与存储过程一律经本函数取时间常量。
-- 配置行缺失时回退内置 normal 默认值（无论当前模式；杜绝演示漏配导致
-- NULL 计费）；未知 key 是编程错误，直接抛错而不是静默返回 NULL；
-- app_state 行缺失按正常模式处理（防御性回退）。
DROP FUNCTION IF EXISTS get_config(TEXT);

CREATE FUNCTION get_config(p_key TEXT) RETURNS INTEGER
LANGUAGE plpgsql STABLE
AS $$
DECLARE
    v_value INTEGER;
BEGIN
    SELECT CASE WHEN s.sim_mode THEN c.sim_value ELSE c.normal_value END
      INTO v_value
      FROM app_config c
      CROSS JOIN (SELECT sim_mode FROM app_state WHERE id = 1) s
     WHERE c.key = p_key;

    IF NOT FOUND THEN
        v_value := CASE p_key
            WHEN 'free_duration'      THEN 60
            WHEN 'billing_unit'       THEN 900
            WHEN 'stationary_timeout' THEN 600
            WHEN 'watchdog_interval'  THEN 60
        END;
        IF v_value IS NULL THEN
            RAISE EXCEPTION '未知的配置键：%', p_key;
        END IF;
        RETURN v_value;
    END IF;

    RETURN v_value;
END;
$$;

-- ============================================================
-- 工单 05：附近车辆检索 / 开始骑行
-- ============================================================

-- 附近车辆检索：以 (p_x, p_y) 为圆心、p_radius_m 为半径（米），返回半径内全部
-- 正常车辆（status=0 且坐标非空），按直线距离升序最多 50 辆。
-- 实现：经纬度 bounding box 粗过滤排除明显圈外的行，再按 haversine 精算
-- （地球半径 6371000 米，与 initdb 直线距离同口径），distance_m 四舍五入到整米。
-- 东西向按赤道每度 111320 米放粗（不按圆心纬度 cos 收缩——收缩会把圆心极侧
-- 边缘极近距离内的车误剔出包络集），框只多不少，精算兜底准确性。
DROP FUNCTION IF EXISTS nearby_bikes(DOUBLE PRECISION, DOUBLE PRECISION, INTEGER);

CREATE FUNCTION nearby_bikes(
    p_x        DOUBLE PRECISION,
    p_y        DOUBLE PRECISION,
    p_radius_m INTEGER DEFAULT 1000
)
RETURNS TABLE (
    bike_id     BIGINT,
    x           DOUBLE PRECISION,
    y           DOUBLE PRECISION,
    distance_m  INTEGER,
    total_rides INTEGER
)
LANGUAGE sql STABLE
AS $$
    WITH candidate AS (
        SELECT b.bike_id,
               b.current_x,
               b.current_y,
               b.total_rides,
               6371000 * 2 * asin(sqrt(
                   power(sin(radians(b.current_y - p_y) / 2), 2)
                   + cos(radians(p_y)) * cos(radians(b.current_y))
                     * power(sin(radians(b.current_x - p_x) / 2), 2)
               )) AS dist
          FROM bikes b
         WHERE b.status = 0
           AND b.current_x IS NOT NULL
           AND b.current_y IS NOT NULL
           -- bounding box 预过滤：每度纬度/经度均按赤道 111320 米放粗
           -- （包络集宁可多留，多留的行由 haversine 精算剔除）
           AND abs(b.current_y - p_y) * 111320.0 <= p_radius_m
           AND abs(b.current_x - p_x) * 111320.0 <= p_radius_m
    )
    SELECT c.bike_id, c.current_x, c.current_y, round(c.dist)::INTEGER, c.total_rides
      FROM candidate c
     WHERE c.dist <= p_radius_m
     ORDER BY c.dist
     LIMIT 50;
$$;

-- 开始骑行（开锁）：插入进行中订单（status=0）并把车辆置为骑行中（status=1）。
-- 业务校验由 trg_orders_before_insert 触发器在 INSERT 前完成（五项校验，任一
-- 不过给具体中文原因）；并发重复开锁（同人/同车）由唯一部分索引兜底（23505）。
-- 时间由应用层传 naive UTC（铁律）；订单 id 不经 OUT 参数回传——调用方（路由层）
-- 随后查自己的进行中订单即可。
DROP PROCEDURE IF EXISTS
    start_ride(BIGINT, BIGINT, DOUBLE PRECISION, DOUBLE PRECISION, TIMESTAMP);

CREATE PROCEDURE start_ride(
    p_user_id    BIGINT,
    p_bike_id    BIGINT,
    p_start_x    DOUBLE PRECISION,
    p_start_y    DOUBLE PRECISION,
    p_start_time TIMESTAMP
)
LANGUAGE plpgsql
AS $$
BEGIN
    -- status 一律由调用方显式给 0（进行中），起点坐标与时间均来自应用层
    INSERT INTO orders (user_id, bike_id, status, start_time, start_location_x, start_location_y)
    VALUES (p_user_id, p_bike_id, 0, p_start_time, p_start_x, p_start_y);

    UPDATE bikes SET status = 1 WHERE bike_id = p_bike_id;
END;
$$;

-- ============================================================
-- 工单 11：热力图数据
-- ============================================================

-- 骑行热力图数据源：把日期范围内的订单起/终点坐标聚合到约百米网格
-- （round 3 位小数：经度 0.001° ≈ 100m）。历史订单无轨迹（track=NULL，
-- ADR 0003），热力图基于起终点坐标而非轨迹。
-- p_kind：'start' 取起点 / 'end' 取终点（终点未知的订单不计入）；非法值抛错。
-- p_start / p_end：按 start_time::date 过滤（含两端），NULL 表示不筛。
-- 日期范围由应用层算好传入（naive UTC），本过程不取当前时间。
DROP FUNCTION IF EXISTS heatmap_data(TEXT, DATE, DATE);

CREATE FUNCTION heatmap_data(p_kind TEXT, p_start DATE, p_end DATE)
RETURNS TABLE(x DOUBLE PRECISION, y DOUBLE PRECISION, weight BIGINT)
LANGUAGE plpgsql STABLE
AS $$
BEGIN
    IF p_kind IS NULL OR p_kind NOT IN ('start', 'end') THEN
        RAISE EXCEPTION '非法 kind（只允许 start / end）：%', p_kind;
    END IF;

    RETURN QUERY
    WITH pts AS (
        SELECT CASE WHEN p_kind = 'start'
                    THEN start_location_x ELSE end_location_x END AS gx,
               CASE WHEN p_kind = 'start'
                    THEN start_location_y ELSE end_location_y END AS gy
        FROM orders
        WHERE (p_start IS NULL OR start_time::date >= p_start)
          AND (p_end   IS NULL OR start_time::date <= p_end)
    )
    SELECT round(gx::numeric, 3)::double precision,
           round(gy::numeric, 3)::double precision,
           COUNT(*)::BIGINT
    FROM pts
    WHERE gx IS NOT NULL AND gy IS NOT NULL
    GROUP BY round(gx::numeric, 3), round(gy::numeric, 3);
END;
$$;
