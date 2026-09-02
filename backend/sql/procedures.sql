-- BikeMS 存储过程：随工单逐步充实（02 充值；04 get_config；05 附近检索/开锁；
-- 06 结算计费；08 报修处理闭环）。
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
-- 工单 06：关锁结算与异常订单
-- ============================================================

-- 球面直线距离（米）：GCJ-02 经纬度两点间，与 initdb 的 _haversine_m 同口径。
-- 供结算距离与后续工单复用（nearby_bikes 的 bbox 粗过滤与精算结构耦合在
-- CTE 里，不强并）。
DROP FUNCTION IF EXISTS geo_distance_m(DOUBLE PRECISION, DOUBLE PRECISION, DOUBLE PRECISION, DOUBLE PRECISION);

CREATE FUNCTION geo_distance_m(
    p_x1 DOUBLE PRECISION,
    p_y1 DOUBLE PRECISION,
    p_x2 DOUBLE PRECISION,
    p_y2 DOUBLE PRECISION
)
RETURNS DOUBLE PRECISION
LANGUAGE sql IMMUTABLE
AS $$
    SELECT 6371000 * 2 * asin(sqrt(
        power(sin(radians(p_y2 - p_y1) / 2), 2)
        + cos(radians(p_y1)) * cos(radians(p_y2))
          * power(sin(radians(p_x2 - p_x1) / 2), 2)
    ));
$$;

-- 计费规则唯一事实源（前端 RidePanel 的本地估算与之对齐）：总时长 ≤ 免费时长
-- → 0 元；否则从开锁起全程 CEIL(时长 / 计费单位) × 1 元，两位小数。
-- 刻度经 get_config 取当前生效值（模式切换即时反映）；时长只由参数时间戳计算
-- （naive UTC 铁律，不在 SQL 里取 now()）。
DROP FUNCTION IF EXISTS calc_ride_fee(TIMESTAMP, TIMESTAMP);

CREATE FUNCTION calc_ride_fee(p_start TIMESTAMP, p_end TIMESTAMP)
RETURNS NUMERIC(10, 2)
LANGUAGE plpgsql STABLE
AS $$
DECLARE
    v_seconds NUMERIC;
BEGIN
    v_seconds := GREATEST(EXTRACT(EPOCH FROM (p_end - p_start)), 0);
    IF v_seconds <= get_config('free_duration') THEN
        RETURN 0.00;
    END IF;
    RETURN CEIL(v_seconds / get_config('billing_unit')) * 1.00;
END;
$$;

-- 结束骑行计费：同一过程服务手动关锁 / 自动锁车 / 管理员强制结束 / 异常订单
-- 结清（spec 实现决策），auto 标记程序化调用（工单 07 的调用方约定）。
--   进行中（status=0）：auto=FALSE 终点 = (p_end_x, p_end_y)（手动提交）；
--   auto=TRUE 终点 = 轨迹尾点（无轨迹回退起点）。计费 calc_ride_fee(start,
--   p_end_time)；余额足够 → 扣款 + 记消费流水（免费为 0 元流水）+ 订单已完成；
--   不足 → 订单转异常挂起、不扣款（ADR 0004）。两种出口都：车辆定格终点并
--   恢复正常、total_rides +1、distance 结算写入（轨迹折线长度，无轨迹按起点
--   终点直线，与历史订单回填同口径）。
--   异常（status=2）：主动结清。忽略 p_end_*；按已记录的 end_time 按当前刻度
--   重算费用，余额不足抛错；足够则扣款 + 记流水 + 转已完成（p_end_time 用作
--   结清时刻的流水时间）。
--   已完成 / 不存在：抛错（并发兜底；HTTP 层有预检，见 routers/orders.py）。
-- 返回 (fee, paid)：fee 本次结算金额；paid 是否已扣款（FALSE = 待支付）。
-- 扣款用 guarded UPDATE（balance >= fee 才扣）原子完成，杜绝 check-then-act
-- 竞态；并发充值只会增余额，方向天然安全。
DROP FUNCTION IF EXISTS end_ride(BIGINT, DOUBLE PRECISION, DOUBLE PRECISION, TIMESTAMP, BOOLEAN);

CREATE FUNCTION end_ride(
    p_order_id BIGINT,
    p_end_x    DOUBLE PRECISION,
    p_end_y    DOUBLE PRECISION,
    p_end_time TIMESTAMP,
    p_auto     BOOLEAN DEFAULT FALSE
)
RETURNS TABLE(fee NUMERIC, paid BOOLEAN)
LANGUAGE plpgsql
AS $$
DECLARE
    v_order  orders%ROWTYPE;
    v_end_x  DOUBLE PRECISION;
    v_end_y  DOUBLE PRECISION;
    v_fee    NUMERIC(10, 2);
    v_paid   BOOLEAN;
    v_dist   DOUBLE PRECISION;
    v_prev_x DOUBLE PRECISION;
    v_prev_y DOUBLE PRECISION;
    v_pt     JSONB;
BEGIN
    -- 行锁串行化同一订单的并发结算（手动关锁 / auto / 结清三方）
    SELECT * INTO v_order FROM orders WHERE order_id = p_order_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION '订单不存在';
    END IF;

    -- NULL 防御：GREATEST(EXTRACT(...), 0) 会把 NULL 时长当 0 秒静默免费结单
    IF p_end_time IS NULL THEN
        RAISE EXCEPTION '结算时刻缺失（时间由应用层传 naive UTC）';
    END IF;

    IF v_order.status = 1 THEN
        RAISE EXCEPTION '订单已结算';
    END IF;

    IF v_order.status = 2 THEN
        IF v_order.end_time IS NULL THEN
            RAISE EXCEPTION '异常订单缺少关锁时间';
        END IF;
        v_fee := calc_ride_fee(v_order.start_time, v_order.end_time);
        UPDATE users SET balance = balance - v_fee
         WHERE user_id = v_order.user_id AND balance >= v_fee;
        IF NOT FOUND THEN
            RAISE EXCEPTION '余额不足，请先充值';
        END IF;
        INSERT INTO transactions (user_id, type, amount, related_id, create_time)
        VALUES (v_order.user_id, 1, -v_fee, p_order_id, p_end_time);
        UPDATE orders SET status = 1 WHERE order_id = p_order_id;
        RETURN QUERY SELECT v_fee, TRUE;
        RETURN;
    END IF;

    -- 进行中订单：先定终点
    IF p_auto THEN
        IF v_order.track IS NOT NULL AND jsonb_array_length(v_order.track) > 0 THEN
            v_pt := v_order.track -> (jsonb_array_length(v_order.track) - 1);
            v_end_x := (v_pt ->> 0)::DOUBLE PRECISION;
            v_end_y := (v_pt ->> 1)::DOUBLE PRECISION;
        ELSE
            v_end_x := v_order.start_location_x;  -- 无轨迹：车未移动，定格起点
            v_end_y := v_order.start_location_y;
        END IF;
    ELSIF p_end_x IS NULL OR p_end_y IS NULL THEN
        RAISE EXCEPTION '手动关锁必须提交终点位置';
    ELSE
        v_end_x := p_end_x;
        v_end_y := p_end_y;
    END IF;

    -- distance = 起点 → 各轨迹点 → 终点的折线长度（ADR 0005）
    v_prev_x := v_order.start_location_x;
    v_prev_y := v_order.start_location_y;
    v_dist := 0;
    IF v_order.track IS NOT NULL THEN
        FOR v_pt IN SELECT jsonb_array_elements(v_order.track) LOOP
            v_dist := v_dist + geo_distance_m(
                v_prev_x, v_prev_y, (v_pt ->> 0)::DOUBLE PRECISION, (v_pt ->> 1)::DOUBLE PRECISION
            );
            v_prev_x := (v_pt ->> 0)::DOUBLE PRECISION;
            v_prev_y := (v_pt ->> 1)::DOUBLE PRECISION;
        END LOOP;
    END IF;
    v_dist := v_dist + geo_distance_m(v_prev_x, v_prev_y, v_end_x, v_end_y);

    v_fee := calc_ride_fee(v_order.start_time, p_end_time);
    UPDATE users SET balance = balance - v_fee
     WHERE user_id = v_order.user_id AND balance >= v_fee;
    v_paid := FOUND;

    UPDATE orders
       SET status = CASE WHEN v_paid THEN 1 ELSE 2 END,
           end_time = p_end_time,
           end_location_x = v_end_x,
           end_location_y = v_end_y,
           distance = round(v_dist)::INTEGER
     WHERE order_id = p_order_id;

    IF v_paid THEN
        INSERT INTO transactions (user_id, type, amount, related_id, create_time)
        VALUES (v_order.user_id, 1, -v_fee, p_order_id, p_end_time);
    END IF;

    -- 车辆即时释放（欠费同样释放，ADR 0004）：定格终点、恢复正常、total_rides +1
    UPDATE bikes
       SET status = 0,
           current_x = v_end_x,
           current_y = v_end_y,
           total_rides = total_rides + 1
     WHERE bike_id = v_order.bike_id;

    RETURN QUERY SELECT v_fee, v_paid;
END;
$$;

-- ============================================================
-- 工单 08：报修处理闭环（管理员）
-- ============================================================

-- 处理待处理报修：p_action 'repair' 修复 / 'scrap' 报废，两出口都把报修标记
-- 已处理并记录处理时刻。车辆去向分工：
--   报废——先置车辆报废（status 2→3），历史订单原样保留；
--   修复——不动车辆，交给 trg_faults_after_handle 触发器（关单时车辆仍处故障
--   态 → 恢复正常 + last_maintenance = 处理时刻）；报废出口因车辆已非故障态被
--   触发器跳过，两个出口共用关单这一个动作。
-- 行锁串行化同一报修的并发处理；已处理 / 不存在抛 P0001 中文原因（路由层预检
-- 404 / 409 之外的第二道防线）。
DROP PROCEDURE IF EXISTS handle_fault(BIGINT, TEXT, TIMESTAMP);

CREATE PROCEDURE handle_fault(
    p_fault_id     BIGINT,
    p_action       TEXT,
    p_handle_time  TIMESTAMP
)
LANGUAGE plpgsql
AS $$
DECLARE
    v_fault faults%ROWTYPE;
BEGIN
    IF p_action NOT IN ('repair', 'scrap') THEN
        RAISE EXCEPTION '非法处理动作（只允许 repair / scrap）：%', p_action;
    END IF;
    -- NULL 防御：处理时刻缺失会把 last_maintenance 写空（触发器按非空关单）
    IF p_handle_time IS NULL THEN
        RAISE EXCEPTION '处理时刻缺失（时间由应用层传 naive UTC）';
    END IF;

    SELECT * INTO v_fault FROM faults WHERE fault_id = p_fault_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION '报修不存在';
    END IF;
    IF v_fault.status <> 0 THEN
        RAISE EXCEPTION '报修已处理';
    END IF;

    IF p_action = 'scrap' THEN
        -- 仅报废仍处故障的车：车辆若已被另行处置（非 2），尊重现状不动
        UPDATE bikes SET status = 3
         WHERE bike_id = v_fault.bike_id AND status = 2;
    END IF;

    UPDATE faults SET status = 1, handled_time = p_handle_time
     WHERE fault_id = p_fault_id;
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
