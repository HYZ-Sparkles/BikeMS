"""接缝测试共享辅助：注册 / 登录 / 请求头（test_auth_api 起多文件复用）。"""

from fastapi.testclient import TestClient


def register_user(
    client: TestClient, username: str = "alice", password: str = "secret123"
) -> dict:
    """注册一个普通用户并返回响应体（含 user_id）。"""
    return client.post(
        "/api/v1/auth/register", json={"username": username, "password": password}
    ).json()


def login_user(
    client: TestClient, username: str = "alice", password: str = "secret123"
) -> str:
    """登录并返回 access_token（失败即断言炸掉，测试只关心成功路径的登录）。"""
    resp = client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert resp.status_code == 200
    return resp.json()["access_token"]


def bearer_headers(token: str) -> dict[str, str]:
    """带 Bearer 登录态的请求头。"""
    return {"Authorization": f"Bearer {token}"}
