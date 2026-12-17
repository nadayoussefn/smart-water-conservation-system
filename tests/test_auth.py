from .conftest import register


def test_register_login_me(client):
    register(client)
    r = client.post("/api/auth/login", json={"email": "FATMA@example.com", "password": "password123"})
    assert r.status_code == 200
    token = r.get_json()["access_token"]
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.get_json()["email"] == "fatma@example.com"
    assert "password_hash" not in me.get_json()


def test_wrong_password_and_duplicate(client):
    register(client)
    assert client.post("/api/auth/login", json={"email": "fatma@example.com", "password": "nope"}).status_code == 401
    r = client.post("/api/auth/register", json={"name": "X", "email": "fatma@example.com", "password": "password123"})
    assert r.status_code == 409


def test_validation(client):
    assert client.post("/api/auth/register", json={"name": "A", "email": "bad", "password": "password123"}).status_code == 400
    assert client.post("/api/auth/register", json={"name": "A", "email": "a@b.co", "password": "short"}).status_code == 400


def test_protected_routes_need_token(client):
    r = client.get("/api/devices")
    assert r.status_code == 401
    assert "error" in r.get_json()
