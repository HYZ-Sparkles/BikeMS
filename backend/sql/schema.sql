-- BikeMS 表结构：随工单逐步充实（users 先行）。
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
