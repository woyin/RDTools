"""Runs the ACP client self-test module under pytest."""

import asyncio
import runpy
import warnings

from app.code_agent import _selftest


def test_fake_stream_write_drain_close():
    stream = _selftest._FakeStream()
    stream.write(b"hello")
    asyncio.run(stream.drain())
    stream.close()
    assert bytes(stream.buffer) == b"hello"
    assert stream.closed


def test_stdio_request_framing_selftest():
    _selftest.test_stdio_request_framing()


def test_normalize_event_variants_selftest():
    _selftest.test_normalize_event_variants()


def test_client_rejects_unknown_transport_selftest():
    _selftest.test_client_rejects_unknown_transport()


def test_selftest_main_block(capsys):
    # runpy re-executes a module pytest already imported; that shadowing
    # RuntimeWarning is expected and harmless here.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        runpy.run_module("app.code_agent._selftest", run_name="__main__")
    assert "ACP self-test OK" in capsys.readouterr().out
