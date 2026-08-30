-- BikeDBMS schema.sql
-- 5 张表 + 索引 + CHECK 约束
-- 执行: psql -U bikemanager -d bikedatabase -f schema.sql

CREATE TABLE users (
    user_id     SERIAL PRIMARY KEY,
    username    VARCHAR(50) NOT NULL UNIQUE,
    password    VARCHAR(255) NOT NULL,
    phone       VARCHAR(20) UNIQUE,
    balance     DECIMAL(10,2) DEFAULT 0 CHECK (balance >= 0),
    credit      SMALLINT DEFAULT 100 CHECK (credit >= 0 AND credit <= 200),
    role        SMALLINT DEFAULT 0 CHECK (role IN (0, 1)),
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_login  TIMESTAMP
);

CREATE TABLE bikes (
    bike_id         VARCHAR(32) PRIMARY KEY,
    status          SMALLINT DEFAULT 0 CHECK (status IN (0, 1, 2, 3)),
    current_x       DOUBLE PRECISION NOT NULL,
    current_y       DOUBLE PRECISION NOT NULL,
    create_time     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_maintenance TIMESTAMP,
    total_rides     INTEGER DEFAULT 0
);
CREATE INDEX idx_bikes_status ON bikes(status);
CREATE INDEX idx_bikes_location ON bikes(current_x, current_y);

CREATE TABLE orders (
    order_id    VARCHAR(32) PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    bike_id     VARCHAR(32) NOT NULL REFERENCES bikes(bike_id) ON DELETE CASCADE,
    start_time  TIMESTAMP NOT NULL,
    end_time    TIMESTAMP,
    start_x     DOUBLE PRECISION NOT NULL,
    start_y     DOUBLE PRECISION NOT NULL,
    end_x       DOUBLE PRECISION,
    end_y       DOUBLE PRECISION,
    track       TEXT,
    status      SMALLINT DEFAULT 0 CHECK (status IN (0, 1, 2))
);
CREATE INDEX idx_orders_user_time ON orders(user_id, start_time);
CREATE INDEX idx_orders_bike ON orders(bike_id);
CREATE INDEX idx_orders_start_time ON orders(start_time);

CREATE TABLE faults (
    report_id   SERIAL PRIMARY KEY,
    bike_id     VARCHAR(32) NOT NULL REFERENCES bikes(bike_id) ON DELETE CASCADE,
    user_id     INTEGER REFERENCES users(user_id) ON DELETE SET NULL,
    description VARCHAR(255) NOT NULL,
    report_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    status      SMALLINT DEFAULT 0 CHECK (status IN (0, 1)),
    handle_time TIMESTAMP
);
CREATE INDEX idx_faults_bike ON faults(bike_id);
CREATE INDEX idx_faults_status ON faults(status);

CREATE TABLE transactions (
    trans_id    SERIAL PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    amount      DECIMAL(10,2) NOT NULL,
    type        SMALLINT NOT NULL CHECK (type IN (1, 2)),
    related_id  VARCHAR(32),
    create_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_trans_user_time ON transactions(user_id, create_time);
