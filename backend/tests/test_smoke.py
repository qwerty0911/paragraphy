def test_app_starts_and_serves_openapi(client):
    response = client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "/auth/login" in paths


def test_problems_are_loaded(client):
    token = client.post(
        "/auth/login", data={"username": "smoke-user", "password": "x"}
    ).json()["access_token"]
    response = client.get("/problems/", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert len(response.json()) > 0
