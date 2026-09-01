-- BikeMS 存储过程：随工单逐步充实（02 充值）。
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
