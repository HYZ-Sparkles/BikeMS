"""认证接缝测试：注册 / 登录 / profile（工单 01 循环 1）。"""

from decimal import Decimal

from fastapi.testclient import TestClient


def _register(client: TestClient, username: str = "alice", password: str = "secret123") -> dict:
    return client.post(
        "/api/v1/auth/register", json={"username": username, "password": password}
    ).json()


def _login(client: TestClient, username: str = "alice", password: str = "secret123") -> str:
    resp = client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert resp.status_code == 200
    return resp.json()["access_token"]


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_register_login_profile_roundtrip(client: TestClient) -> None:
    """注册 → 登录拿登录态 → 查看个人信息，三者贯通。"""
    resp = client.post(
        "/api/v1/auth/register", json={"username": "alice", "password": "secret123"}
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["username"] == "alice"
    assert body["role"] == 0  # 注册仅开放普通用户
    assert body["credit"] == 100
    assert Decimal(body["balance"]) == 0  # 金额经 JSON 序列化为字符串

    token = _login(client)
    assert token

    resp = client.get("/api/v1/auth/profile", headers=_bearer(token))
    assert resp.status_code == 200
    profile = resp.json()
    assert profile["username"] == "alice"
    assert profile["last_login"] is not None  # 登录应更新 last_login


def test_register_duplicate_username_rejected(client: TestClient) -> None:
    """用户名全局唯一：重复注册返回 409。"""
    _register(client, "alice")
    resp = client.post(
        "/api/v1/auth/register", json={"username": "alice", "password": "secret123"}
    )
    assert resp.status_code == 409


def test_register_validation_rejected(client: TestClient) -> None:
    """用户名 3~20 字符、密码至少 6 位：越界返回 422。"""
    cases = [
        {"username": "ab", "password": "secret123"},  # 用户名过短
        {"username": "a" * 21, "password": "secret123"},  # 用户名过长
        {"username": "alice", "password": "12345"},  # 密码过短
    ]
    for payload in cases:
        resp = client.post("/api/v1/auth/register", json=payload)
        assert resp.status_code == 422, payload


def test_login_wrong_password_rejected(client: TestClient) -> None:
    """密码错误返回 401。"""
    _register(client, "alice")
    resp = client.post(
        "/api/v1/auth/login", json={"username": "alice", "password": "wrongpass"}
    )
    assert resp.status_code == 401


def test_profile_requires_valid_login_state(client: TestClient) -> None:
    """无登录态或无效登录态访问 profile 返回 401。"""
    resp = client.get("/api/v1/auth/profile")
    assert resp.status_code == 401

    resp = client.get("/api/v1/auth/profile", headers=_bearer("not-a-jwt"))
    assert resp.status_code == 401


def test_change_password_revokes_old_login_state(client: TestClient) -> None:
    """改密成功后旧登录态立即失效，新密码可重新登录（ADR 0007）。"""
    _register(client, "alice", "secret123")
    old_token = _login(client, "alice", "secret123")

    resp = client.post(
        "/api/v1/auth/change-password",
        headers=_bearer(old_token),
        json={"old_password": "secret123", "new_password": "newsecret456"},
    )
    assert resp.status_code == 204

    # 旧登录态立即失效
    resp = client.get("/api/v1/auth/profile", headers=_bearer(old_token))
    assert resp.status_code == 401

    # 旧密码不能再登录；新密码登录后登录态可用
    resp = client.post(
        "/api/v1/auth/login", json={"username": "alice", "password": "secret123"}
    )
    assert resp.status_code == 401

    new_token = _login(client, "alice", "newsecret456")
    resp = client.get("/api/v1/auth/profile", headers=_bearer(new_token))
    assert resp.status_code == 200


def test_change_password_wrong_old_password_rejected(client: TestClient) -> None:
    """原密码错误返回 400，且当前登录态不受影响。"""
    _register(client, "alice", "secret123")
    token = _login(client, "alice", "secret123")

    resp = client.post(
        "/api/v1/auth/change-password",
        headers=_bearer(token),
        json={"old_password": "wrongold1", "new_password": "newsecret456"},
    )
    assert resp.status_code == 400

    resp = client.get("/api/v1/auth/profile", headers=_bearer(token))
    assert resp.status_code == 200
