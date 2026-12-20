"""응답 없는 외부 서버를 끝없이 기다리지 않는지 확인한다.

연결은 받지만 답하지 않는 로컬 소켓에 실제 클라이언트를 붙인다.
"""

import socket
import time
from dataclasses import replace

import pytest

TIMEOUT = 0.5


@pytest.fixture
def silent_port():
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(16)
        yield server.getsockname()[1]


@pytest.mark.parametrize("streaming", [True, False])
def test_llm_call_times_out(silent_port, monkeypatch, streaming):
    from agent import model

    monkeypatch.setattr(
        model,
        "settings",
        replace(
            model.settings,
            ai_cloud_api_key="test",
            ai_cloud_base_url=f"http://127.0.0.1:{silent_port}/v1",
            ai_cloud_streaming=streaming,
            ai_cloud_timeout_seconds=TIMEOUT,
        ),
    )
    model._create_chat_model.cache_clear()
    try:
        chat_model = model._create_chat_model()
        started = time.perf_counter()
        with pytest.raises(Exception, match="(?i)timed out"):
            chat_model.invoke("안녕")
        # SDK가 기본 2번 재시도하므로 (1 + 2)번의 제한 시간 + 대기 시간 안에 끝난다.
        assert time.perf_counter() - started < 10
    finally:
        model._create_chat_model.cache_clear()


def test_spelling_call_times_out(silent_port, monkeypatch):
    from agent.integrations import spelling

    monkeypatch.setenv("BAREUN_API_KEY", "koba-test")
    monkeypatch.setenv("BAREUN_HOST", "127.0.0.1")
    monkeypatch.setenv("BAREUN_PORT", str(silent_port))
    monkeypatch.setattr(
        spelling, "settings", replace(spelling.settings, bareun_timeout_seconds=TIMEOUT)
    )
    spelling._get_corrector.cache_clear()
    try:
        corrector = spelling._get_corrector()
        started = time.perf_counter()
        with pytest.raises(Exception, match="(?i)timed out"):
            corrector.correct_error(content="안녕")
        assert time.perf_counter() - started < 5
    finally:
        spelling._get_corrector.cache_clear()
