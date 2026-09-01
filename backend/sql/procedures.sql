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

-- ============================================================
-- 工单 11：热力图数据
-- ============================================================
