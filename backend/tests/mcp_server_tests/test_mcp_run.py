"""Tests for MCP server startup script."""


def test_main_runs_uvicorn_when_mcp_enabled(monkeypatch):
    import mcp_run

    calls = {}

    class Settings:
        class mcp:
            enabled = True
            host = "127.0.0.1"
            port = 9001

    def fake_run(app, host, port):
        calls["app"] = app
        calls["host"] = host
        calls["port"] = port

    monkeypatch.setattr(mcp_run, "get_mcp_settings", lambda: Settings())
    monkeypatch.setattr(mcp_run.uvicorn, "run", fake_run)

    assert mcp_run.main([]) == 0
    assert calls["app"] is mcp_run.app
    assert calls["host"] == "127.0.0.1"
    assert calls["port"] == 9001


def test_main_does_not_run_uvicorn_when_mcp_disabled(monkeypatch):
    import mcp_run

    class Settings:
        class mcp:
            enabled = False
            host = "127.0.0.1"
            port = 9001

    monkeypatch.setattr(mcp_run, "get_mcp_settings", lambda: Settings())
    monkeypatch.setattr(
        mcp_run.uvicorn,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("run called")),
    )

    assert mcp_run.main([]) == 1
