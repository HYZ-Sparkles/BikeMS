"""模拟模式接缝测试：全局切换 / 状态查询 / get_config 回退（工单 04，ADR 0008）。"""

import asyncpg
import pytest
from fastapi.testclient import TestClient

from helpers import bearer_headers, db_execute, db_fetch, db_fetchval, login_user, register_user

# 四项时间刻度（秒）：normal 真实刻度 / sim 演示刻度（与 seed.sql 一致）
NORMAL_SCALES = {
    "free_duration": 60,
    "billing_unit": 900,
    "stationary_timeout": 600,
    "watchdog_interval": 60,
}
SIM_SCALES = {
    "free_duration": 5,
    "billing_unit": 30,
    "stationary_timeout": 60,
    "watchdog_interval": 10,
}


def _get_status(client: TestClient, token: str) -> dict:
    resp = client.get("/api/v1/sim/status", headers=bearer_headers(token))
    assert resp.status_code == 200
    return resp.json()


def _toggle(client: TestClient, token: str) -> dict:
    resp = client.post("/api/v1/sim/toggle", headers=bearer_headers(token))
    assert resp.status_code == 200
    return resp.json()


# ============================================================
# 登录态
# ============================================================
def test_sim_endpoints_require_login(client: TestClient) -> None:
    """未登录访问状态查询与切换接口返回 401。"""
    resp = client.get("/api/v1/sim/status")
    assert resp.status_code == 401

    resp = client.post("/api/v1/sim/toggle")
    assert resp.status_code == 401


# ============================================================
# 全局切换：任意用户可切、全体一致可见
# ============================================================
def test_toggle_flips_global_mode_for_every_user(client: TestClient) -> None:
    """一个用户切换全局模式后，其他用户（未做任何操作）的状态查询一致返回当前模式。"""
    register_user(client, "alice")
    register_user(client, "bob")
    alice = login_user(client, "alice")
    bob = login_user(client, "bob")

    # 初始为正常模式，两个用户读到同一全局状态
    assert _get_status(client, alice)["sim_mode"] is False
    assert _get_status(client, bob)["sim_mode"] is False

    # alice 开启：切换响应即新状态，bob 直接看到模拟模式
    assert _toggle(client, alice)["sim_mode"] is True
    assert _get_status(client, bob)["sim_mode"] is True
    assert db_fetchval("SELECT sim_mode FROM app_state WHERE id = 1") is True

    # bob 关闭：恢复正常模式，alice 同步看到
    assert _toggle(client, bob)["sim_mode"] is False
    assert _get_status(client, alice)["sim_mode"] is False


def test_status_scales_follow_mode(client: TestClient) -> None:
    """状态查询携带四项刻度：正常模式取 normal 值、模拟模式取 sim 值。"""
    register_user(client, "alice")
    token = login_user(client, "alice")

    assert _get_status(client, token)["scales"] == NORMAL_SCALES

    body = _toggle(client, token)
    assert body["sim_mode"] is True
    assert body["scales"] == SIM_SCALES
    assert _get_status(client, token)["scales"] == SIM_SCALES


def test_get_config_reads_effective_value_by_mode(client: TestClient) -> None:
    """get_config（查库）：模式由 app_state 决定，切换后立即按新刻度取值。"""
    register_user(client, "alice")
    token = login_user(client, "alice")

    assert db_fetchval("SELECT get_config('billing_unit')") == 900
    _toggle(client, token)
    assert db_fetchval("SELECT get_config('billing_unit')") == 30


# ============================================================
# 回退：配置行 / 状态行缺失
# ============================================================
def test_get_config_falls_back_to_normal_default_when_row_missing(client: TestClient) -> None:
    """配置行缺失：get_config 回退内置 normal 默认值而非 NULL（两种模式下都是），
    且回退值与 seed.sql 种子值一致——钉死两处副本不漂移。"""
    register_user(client, "alice")
    token = login_user(client, "alice")

    seeded_normal = db_fetchval("SELECT normal_value FROM app_config WHERE key = 'free_duration'")
    db_execute("DELETE FROM app_config WHERE key = 'free_duration'")

    # 正常模式：回退 normal 默认
    assert db_fetchval("SELECT get_config('free_duration')") == 60 == seeded_normal
    # 模拟模式：缺失行同样回退 normal 默认（不是 sim 值，更不是 NULL）
    _toggle(client, token)
    assert db_fetchval("SELECT get_config('free_duration')") == 60
    # 经 API 读同样走 get_config 回退路径
    assert _get_status(client, token)["scales"]["free_duration"] == 60


def test_get_config_unknown_key_raises(client: TestClient) -> None:
    """未知配置 key（拼错键名）直接抛错，而不是静默返回 NULL 计费。"""
    with pytest.raises(asyncpg.PostgresError):
        db_fetchval("SELECT get_config('unit_price')")


def test_app_state_missing_defaults_to_normal_and_toggle_self_heals(client: TestClient) -> None:
    """app_state 单行被清掉：状态查询按正常模式回退；切换经 upsert 自愈重建单行。"""
    register_user(client, "alice")
    token = login_user(client, "alice")

    db_execute("DELETE FROM app_state")
    body = _get_status(client, token)
    assert body["sim_mode"] is False
    assert body["scales"] == NORMAL_SCALES

    assert _toggle(client, token)["sim_mode"] is True
    rows = db_fetch("SELECT sim_mode FROM app_state")
    assert len(rows) == 1
    assert rows[0]["sim_mode"] is True


# ============================================================
# 可配置面：只有时间刻度
# ============================================================
def test_app_config_contains_only_time_scales() -> None:
    """app_config 只允许四项时间刻度：单价 / 位移阈值 / 轨迹点数上限
    保持代码字面量，不得混进可配置表。"""
    rows = db_fetch("SELECT key FROM app_config ORDER BY key")
    assert [row["key"] for row in rows] == sorted(NORMAL_SCALES)
