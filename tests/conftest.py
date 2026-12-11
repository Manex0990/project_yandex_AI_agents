import pytest


@pytest.fixture(autouse=True)
def isolate_mcp_log(tmp_path, monkeypatch):
    log_path = tmp_path / "mcp_calls.jsonl"
    monkeypatch.setenv("MCP_CALLS_PATH", str(log_path))
    from app import mcp_server

    monkeypatch.setattr(mcp_server, "MCP_LOG_PATH", log_path)
