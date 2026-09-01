-- BikeMS 配置种子（工单 04）：幂等 upsert，schema 重建后装载与每测复位共用。
-- 值与 get_config 的内置回退默认值必须一致（test_sim_api 钉死两处不漂移）。

INSERT INTO app_config (key, normal_value, sim_value) VALUES
    ('free_duration', 60, 5),        -- 免费时长（秒）
    ('billing_unit', 900, 30),       -- 计费单位（秒）
    ('stationary_timeout', 600, 60), -- 静止超时（秒）
    ('watchdog_interval', 60, 10)    -- watchdog 扫描间隔（秒）
ON CONFLICT (key) DO UPDATE
    SET normal_value = EXCLUDED.normal_value,
        sim_value = EXCLUDED.sim_value;

-- 单行状态复位为正常模式（行被清掉时顺带补种）
INSERT INTO app_state (id, sim_mode) VALUES (1, FALSE)
ON CONFLICT (id) DO UPDATE SET sim_mode = FALSE;
