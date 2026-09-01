-- BikeMS 表结构：随工单逐步充实（01 users；02 transactions；03 bikes / orders；
-- 04 app_config / app_state）。
-- 幂等重建：先 DROP 再 CREATE；执行本脚本会清空相关业务表。

DROP TABLE IF EXISTS transactions, faults, orders, bikes, app_config, app_state, users CASCADE;

CREATE TABLE users (
    user_id        BIGSERIAL    PRIMARY KEY,
    username       VARCHAR(20)  NOT NULL UNIQUE,
    password       VARCHAR(255) NOT NULL,
    balance        DECIMAL(10,2) NOT NULL DEFAULT 0 CHECK (balance >= 0),
    credit         SMALLINT     NOT NULL DEFAULT 100 CHECK (credit BETWEEN 0 AND 200),
    role           SMALLINT     NOT NULL DEFAULT 0 CHECK (role IN (0, 1)),
    -- 时间列一律由应用层写 naive UTC（见 bikems/timeutil.py），不给 DB 本地时区默认值
    pwd_changed_at TIMESTAMP    NOT NULL,
    created_at     TIMESTAMP    NOT NULL,
    last_login     TIMESTAMP    NULL
);

-- 车辆状态四态：0 正常 / 1 骑行中 / 2 故障 / 3 报废；运行期不增删车辆
CREATE TABLE bikes (
    bike_id          BIGSERIAL      PRIMARY KEY,
    status           SMALLINT       NOT NULL DEFAULT 0 CHECK (status IN (0, 1, 2, 3)),
    -- 空闲车实时位置 = 最近一次骑行的终点；仅关锁结算时定格写入（坐标 GCJ-02）
    current_x        DOUBLE PRECISION NULL,
    current_y        DOUBLE PRECISION NULL,
    total_rides      INTEGER        NOT NULL DEFAULT 0,
    last_maintenance TIMESTAMP      NULL,
    created_at       TIMESTAMP      NOT NULL
);

CREATE INDEX idx_bikes_status ON bikes (status);
CREATE INDEX idx_bikes_current_xy ON bikes (current_x, current_y);

-- 订单状态三态：0 进行中 / 1 已完成 / 2 异常（异常的业务语义是待支付，ADR 0004）
CREATE TABLE orders (
    order_id         BIGSERIAL      PRIMARY KEY,
    user_id          BIGINT         NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    bike_id          BIGINT         NOT NULL REFERENCES bikes (bike_id) ON DELETE CASCADE,
    status           SMALLINT       NOT NULL DEFAULT 0 CHECK (status IN (0, 1, 2)),
    start_time       TIMESTAMP      NOT NULL,
    start_location_x DOUBLE PRECISION NOT NULL,
    start_location_y DOUBLE PRECISION NOT NULL,
    end_time         TIMESTAMP      NULL,
    end_location_x   DOUBLE PRECISION NULL,
    end_location_y   DOUBLE PRECISION NULL,
    -- track JSONB 承载轨迹与实时位置（最新点即骑行中车辆位置）；
    -- 历史订单一律 NULL（点云非轨迹，ADR 0003）
    track            JSONB          NULL,
    -- distance 为结算产物（ADR 0005）：关锁结算时写入轨迹长度，
    -- 历史订单由 init_db 按起终点直线距离回填；单位米；不落库 duration/fee
    distance         INTEGER        NULL
);

-- 部分唯一索引防并发重复开锁：同一用户 / 同一车同时至多一单进行中
CREATE UNIQUE INDEX uq_orders_user_inprogress ON orders (user_id) WHERE status = 0;
CREATE UNIQUE INDEX uq_orders_bike_inprogress ON orders (bike_id) WHERE status = 0;
CREATE INDEX idx_orders_user_start ON orders (user_id, start_time);
CREATE INDEX idx_orders_bike_start ON orders (bike_id, start_time);
CREATE INDEX idx_orders_start_time ON orders (start_time);

-- 交易流水：amount 正充值负消费；type 0 充值 / 1 消费
CREATE TABLE transactions (
    transaction_id BIGSERIAL      PRIMARY KEY,
    user_id        BIGINT         NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    type           SMALLINT       NOT NULL CHECK (type IN (0, 1)),
    amount         DECIMAL(10, 2) NOT NULL,
    -- 符号语义由库层保证：充值恒为正；消费为零或负（免费窗口可能产生 0 元消费流水）
    CONSTRAINT chk_transactions_sign CHECK (
        (type = 0 AND amount > 0) OR (type = 1 AND amount <= 0)
    ),
    -- 消费流水关联的订单（充值为 NULL）；订单删除时保留账目、置空关联
    related_id     BIGINT         NULL REFERENCES orders (order_id) ON DELETE SET NULL,
    create_time    TIMESTAMP      NOT NULL
);

CREATE INDEX idx_transactions_user_time ON transactions (user_id, create_time);

-- 业务时间刻度双值表（ADR 0008）：normal_value 真实刻度 / sim_value 演示刻度，
-- 生效值由 get_config(key) 按当前模式解析（见 procedures.sql）。
-- 仅参数化时间刻度；单价、位移阈值、轨迹点数上限保持代码字面量，不入本表。
CREATE TABLE app_config (
    key          VARCHAR(50)  PRIMARY KEY,
    normal_value INTEGER      NOT NULL CHECK (normal_value > 0),
    sim_value    INTEGER      NOT NULL CHECK (sim_value > 0)
);

-- 全局模式单行表（id 恒为 1）：TRUE = 模拟模式（演示刻度全局生效）
CREATE TABLE app_state (
    id       SMALLINT PRIMARY KEY CHECK (id = 1),
    sim_mode BOOLEAN  NOT NULL DEFAULT FALSE
);

-- 故障报修（工单 11 立表，业务流与触发器在工单 08）：fault_type 0 刹车 /
-- 1 轮胎 / 2 车锁 / 3 其他；status 0 待处理 / 1 已处理。
-- user_id 对用户 SET NULL：用户删除后保留故障历史；车辆删除则级联清理。
-- 时间列仍由应用层写 naive UTC（见 bikems/timeutil.py）
CREATE TABLE faults (
    fault_id     BIGSERIAL     PRIMARY KEY,
    bike_id      BIGINT        NOT NULL REFERENCES bikes (bike_id) ON DELETE CASCADE,
    user_id      BIGINT        NULL REFERENCES users (user_id) ON DELETE SET NULL,
    fault_type   SMALLINT      NOT NULL CHECK (fault_type BETWEEN 0 AND 3),
    description  VARCHAR(500)  NULL,
    status       SMALLINT      NOT NULL DEFAULT 0 CHECK (status IN (0, 1)),
    create_time  TIMESTAMP     NOT NULL,
    handled_time TIMESTAMP     NULL
);

CREATE INDEX idx_faults_status ON faults (status);
