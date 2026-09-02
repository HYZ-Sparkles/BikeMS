-- BikeMS 触发器：随工单逐步充实（05 开锁五项校验；08 报修 / 处理闭环）。
-- 铁律：本文件不做任何时间运算、不使用 now()/CURRENT_TIMESTAMP——时间一律由
-- 应用层以 naive UTC 写入业务行（见 bikems/timeutil.py）；触发器只转抄行上
-- 已有的应用层时刻（如 last_maintenance = NEW.handled_time），不自行产生时间。
-- 幂等：先 DROP TRIGGER/FUNCTION IF EXISTS 再 CREATE，可重复执行（测试基座每次
-- 会话都会整体重放；init_db 历史导入会按名禁用本触发器，见 bikems/initdb.py）。

-- ============================================================
-- 工单 05：开锁五项校验（BEFORE INSERT ON orders）
-- ============================================================
-- 开锁即插入进行中订单（status=0，见 procedures.sql 的 start_ride）。插入前按序
-- 校验五项业务规则，任一不过 RAISE EXCEPTION 带具体中文原因（SQLSTATE P0001），
-- 路由层把异常原文翻译为 400 detail 返回前端（见 routers/orders.py）：
--   1. 无进行中订单      2. 无未结清异常订单      3. 信用分 >= 60
--   4. 余额 >= 1 元      5. 车辆存在且正常（status=0）
-- 注：并发竞态（两请求同时通过校验）由 schema.sql 的唯一部分索引
-- uq_orders_user_inprogress / uq_orders_bike_inprogress 兜底拒绝（23505），
-- 触发器只负责给出可读的拒绝原因。
DROP TRIGGER IF EXISTS trg_orders_before_insert ON orders;
DROP FUNCTION IF EXISTS fn_orders_before_insert();

CREATE FUNCTION fn_orders_before_insert() RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    v_balance NUMERIC(10, 2);
    v_credit  SMALLINT;
    v_bike    SMALLINT;
BEGIN
    -- 1. 该用户已有进行中订单
    IF EXISTS (SELECT 1 FROM orders o WHERE o.user_id = NEW.user_id AND o.status = 0) THEN
        RAISE EXCEPTION '已有进行中订单，请先结束当前骑行';
    END IF;

    -- 2. 该用户存在未结清异常订单（status=2 待支付挂起，ADR 0004）
    IF EXISTS (SELECT 1 FROM orders o WHERE o.user_id = NEW.user_id AND o.status = 2) THEN
        RAISE EXCEPTION '存在未结清的异常订单，请先结算';
    END IF;

    SELECT balance, credit INTO v_balance, v_credit
      FROM users WHERE user_id = NEW.user_id;
    -- 悬空 user_id 由 FK 兜底拦截，这里只是给出可读原因
    IF NOT FOUND THEN
        RAISE EXCEPTION '用户不存在';
    END IF;

    -- 3. 信用分门槛（预留规则，ADR 0002：当前只增不减、不可达，仍保留校验）
    IF v_credit < 60 THEN
        RAISE EXCEPTION '信用分不足，暂时无法骑行';
    END IF;

    -- 4. 余额门槛：至少 1 元（单价 1 元/计费单位的最低预付能力）
    IF v_balance < 1 THEN
        RAISE EXCEPTION '余额不足 1 元，请先充值';
    END IF;

    -- 5. 车辆存在且当前可用（四态：0 正常 / 1 骑行中 / 2 故障 / 3 报废）
    SELECT status INTO v_bike FROM bikes WHERE bike_id = NEW.bike_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION '车辆不存在';
    END IF;
    IF v_bike <> 0 THEN
        RAISE EXCEPTION '车辆当前不可用';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_orders_before_insert
    BEFORE INSERT ON orders
    FOR EACH ROW
    EXECUTE FUNCTION fn_orders_before_insert();

-- ============================================================
-- 工单 08：报修后（AFTER INSERT ON faults）/ 修复后（AFTER UPDATE ON faults）
-- ============================================================
-- 报修只经关锁流程发起（routers/orders.py 的 lock 带 fault 参数），与结算同一
-- 事务：end_ride 先把车辆释放为正常，这里再转故障——报修人看到的是「提交即生效」。
DROP TRIGGER IF EXISTS trg_faults_after_insert ON faults;
DROP FUNCTION IF EXISTS fn_faults_after_insert();

CREATE FUNCTION fn_faults_after_insert() RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    -- 车辆立即转故障：附近检索（nearby_bikes）只取 status=0，故障车自然消失
    UPDATE bikes SET status = 2 WHERE bike_id = NEW.bike_id;

    -- 报修人信用分 +5、上限 200（ADR 0001：加分来源唯一为报修奖励；ADR 0002：
    -- 只增不减）。LEAST 钳到 200：触及上限后再报修不加分（credit CHECK 0~200 兜底）。
    -- user_id 为 NULL（报修人被删除，FK SET NULL）时 UPDATE 不命中，故障历史照留。
    IF NEW.user_id IS NOT NULL THEN
        UPDATE users SET credit = LEAST(credit + 5, 200) WHERE user_id = NEW.user_id;
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_faults_after_insert
    AFTER INSERT ON faults
    FOR EACH ROW
    EXECUTE FUNCTION fn_faults_after_insert();

-- 处理闭环的「修复后」半边：报修从待处理转已处理时，若车辆仍处故障态则恢复
-- 正常并更新最后维护时间（= 处理时刻）。报废出口（handle_fault 的 p_action=
-- 'scrap'）在关单前已把车辆置为报废（3），触发器看到非故障态即跳过——两个
-- 出口共用「关单」这一个动作，车辆去向由关单前的车辆状态决定。
DROP TRIGGER IF EXISTS trg_faults_after_handle ON faults;
DROP FUNCTION IF EXISTS fn_faults_after_handle();

CREATE FUNCTION fn_faults_after_handle() RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    v_bike SMALLINT;
BEGIN
    SELECT status INTO v_bike FROM bikes WHERE bike_id = NEW.bike_id;
    -- 仅修复仍处故障的车辆：已被报废处置（或其余态）的不动，防报废被翻回正常
    IF FOUND AND v_bike = 2 THEN
        UPDATE bikes
           SET status = 0,
               last_maintenance = NEW.handled_time
         WHERE bike_id = NEW.bike_id;
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_faults_after_handle
    AFTER UPDATE ON faults
    FOR EACH ROW
    WHEN (OLD.status = 0 AND NEW.status = 1 AND NEW.handled_time IS NOT NULL)
    EXECUTE FUNCTION fn_faults_after_handle();
