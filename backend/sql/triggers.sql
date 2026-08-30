-- BikeDBMS triggers.sql
-- 4 个触发器：订单前置校验、订单完成、故障报修、故障修复

-- ============================================================
-- Trigger 1: 订单前置条件校验 (BEFORE INSERT)
-- 检查用户余额 >= 1 元、单车状态 = 0 (正常)
-- ============================================================
CREATE OR REPLACE FUNCTION check_order_preconditions() RETURNS TRIGGER AS $$
DECLARE
    v_balance DECIMAL(10,2);
    v_bike_status SMALLINT;
BEGIN
    SELECT balance INTO v_balance FROM users WHERE user_id = NEW.user_id;
    IF v_balance IS NULL OR v_balance < 1 THEN
        RAISE EXCEPTION '余额不足：当前 % 元，开始骑行至少需要 1 元', COALESCE(v_balance, 0);
    END IF;

    SELECT status INTO v_bike_status FROM bikes WHERE bike_id = NEW.bike_id;
    IF v_bike_status IS NULL THEN
        RAISE EXCEPTION '单车不存在: %', NEW.bike_id;
    END IF;
    IF v_bike_status != 0 THEN
        RAISE EXCEPTION '车辆不可用：当前状态 %', v_bike_status;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trigger_before_order_insert ON orders;
CREATE TRIGGER trigger_before_order_insert
BEFORE INSERT ON orders
FOR EACH ROW EXECUTE FUNCTION check_order_preconditions();


-- ============================================================
-- Trigger 2: 订单完成后联动 (AFTER UPDATE)
-- 当 status 由 0 → 1：
--   - 单车位置更新为订单终点，状态恢复为 0 (可借)
--   - 用户余额扣减（1元/15分钟）
--   - 写入消费交易流水
-- ============================================================
CREATE OR REPLACE FUNCTION handle_order_completion() RETURNS TRIGGER AS $$
DECLARE
    v_fee DECIMAL(10,2);
    v_seconds DOUBLE PRECISION;
    v_minutes INTEGER;
BEGIN
    -- 仅订单从进行中(0) → 已完成(1) 才触发
    IF NEW.status = 1 AND OLD.status = 0 AND NEW.end_time IS NOT NULL THEN
        -- 计算费用（1 元 / 15 分钟，不足 15 分钟按 15 分钟计）
        v_seconds := EXTRACT(EPOCH FROM (NEW.end_time - NEW.start_time));
        v_minutes := CEIL(v_seconds / 60.0);
        v_fee := CEIL(v_minutes / 15.0);

        -- 更新单车：位置 → 终点，状态 → 可借，累计骑行次数 +1
        UPDATE bikes
        SET current_x = NEW.end_x,
            current_y = NEW.end_y,
            status = 0,
            total_rides = total_rides + 1
        WHERE bike_id = NEW.bike_id;

        -- 扣减用户余额
        UPDATE users SET balance = balance - v_fee WHERE user_id = NEW.user_id;

        -- 写入交易流水（type=2 表示消费，amount 取负）
        INSERT INTO transactions(user_id, amount, type, related_id)
        VALUES (NEW.user_id, -v_fee, 2, NEW.order_id);
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trigger_after_order_complete ON orders;
CREATE TRIGGER trigger_after_order_complete
AFTER UPDATE OF end_time ON orders
FOR EACH ROW EXECUTE FUNCTION handle_order_completion();


-- ============================================================
-- Trigger 3: 故障报修后联动 (AFTER INSERT)
-- 单车状态变为 2 (故障)；报修用户信用分 +1（上限 200）
-- ============================================================
CREATE OR REPLACE FUNCTION handle_fault_report() RETURNS TRIGGER AS $$
BEGIN
    -- 对应单车置为故障状态
    UPDATE bikes SET status = 2 WHERE bike_id = NEW.bike_id;

    -- 报修用户信用分 +1，上限 200
    IF NEW.user_id IS NOT NULL THEN
        UPDATE users SET credit = LEAST(credit + 1, 200) WHERE user_id = NEW.user_id;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trigger_after_fault_report ON faults;
CREATE TRIGGER trigger_after_fault_report
AFTER INSERT ON faults
FOR EACH ROW EXECUTE FUNCTION handle_fault_report();


-- ============================================================
-- Trigger 4: 故障修复后联动 (BEFORE UPDATE)
-- 当 faults.status 由 0 → 1：单车恢复为 0 (可借)、更新 last_maintenance
-- ============================================================
CREATE OR REPLACE FUNCTION handle_fault_fix() RETURNS TRIGGER AS $$
BEGIN
    -- 仅故障从未处理(0) → 已处理(1) 时触发
    IF NEW.status = 1 AND OLD.status = 0 THEN
        -- 对应单车恢复为正常状态，并更新最近维护时间
        UPDATE bikes
        SET status = 0,
            last_maintenance = now()
        WHERE bike_id = NEW.bike_id;

        -- 自动记录处理时间（BEFORE 触发器可改 NEW）
        NEW.handle_time := now();
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trigger_after_fault_fix ON faults;
CREATE TRIGGER trigger_after_fault_fix
BEFORE UPDATE OF status ON faults
FOR EACH ROW EXECUTE FUNCTION handle_fault_fix();
