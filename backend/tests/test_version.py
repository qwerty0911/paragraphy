def test_version_without_build_info(client, monkeypatch):
    for name in ("APP_VERSION", "GIT_COMMIT", "BUILD_TIME"):
        monkeypatch.delenv(name, raising=False)
    response = client.get("/version")
    assert response.status_code == 200
    assert response.json() == {
        "version": None,
        "commit": None,
        "commit_short": None,
        "build_time": None,
    }


def test_version_reads_build_args(client, monkeypatch):
    monkeypatch.setenv("APP_VERSION", "v1.2.0")
    monkeypatch.setenv("GIT_COMMIT", "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678")
    monkeypatch.setenv("BUILD_TIME", "2026-12-19T10:00:00+09:00")
    body = client.get("/version").json()
    assert body["version"] == "v1.2.0"
    assert body["commit_short"] == "a1b2c3d"
    assert body["build_time"] == "2026-12-19T10:00:00+09:00"
