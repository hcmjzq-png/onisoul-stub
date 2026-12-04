"""Regression coverage for portrait delivery over the normal Proxy and Stub handlers."""
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPMessage, IncompleteRead
from pathlib import Path
from queue import Queue
from subprocess import check_output
from threading import Thread
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app import main
from app.business.registry import Registry
from app.transport import dynamic_character_assets, http_server
from app.transport.static import ASSET_CACHE, StaticFiles
from tools import proxy80


@contextmanager
def running(server):
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@contextmanager
def get(port, path, headers=None, *, method="GET"):
    conn = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        conn.request(method, path, headers=headers or {})
        with conn.getresponse() as response:
            yield response
    finally:
        conn.close()


def test_stub_and_proxy_label_truncation_and_keep_static_semantics(tmp_path, monkeypatch, caplog):
    payload = bytes(range(251)) * 600
    path = tmp_path / "bundles" / "chara" / "fixture.unity3d"
    path.parent.mkdir(parents=True)
    path.write_bytes(payload)
    url = "/client/pc/jp/assets/chara/fixture.unity3d"

    class FaultyFile:
        def __init__(self, underlying):
            self.underlying = underlying
            self.remaining = 8192

        def read(self, size):
            result = self.underlying.read(min(size, self.remaining))
            self.remaining -= len(result)
            return result

        def __getattr__(self, name):
            return getattr(self.underlying, name)

    captured = Queue()
    monkeypatch.setattr(proxy80, "write_rec", captured.put)
    static = StaticFiles(tmp_path / "web", tmp_path / "bundles", tmp_path / "cache")
    with running(http_server.serve("127.0.0.1", 0, Registry(), static)) as stub_port:
        class Proxy(proxy80.Handler):
            upstream_port = stub_port

        with running(proxy80.Server(("127.0.0.1", 0), Proxy)) as port:
            with get(port, url) as response:
                assert response.status == 200 and response.read() == payload
                assert response.getheader("Cache-Control") == ASSET_CACHE
                tag = response.getheader("ETag")
            row = captured.get(timeout=3)
            assert row["outcome"] == "ok" and row["upstream_read_bytes"] == len(payload)
            assert row["downstream_written_bytes"] == row["declared_length"] == len(payload)

            with get(port, url, {"Range": "bytes=1-9"}) as response:
                assert response.status == 206 and response.read() == payload[1:10]
            assert captured.get(timeout=3)["downstream_written_bytes"] == 9

            with get(port, url, {"If-None-Match": tag}) as response:
                assert response.status == 304 and response.getheader("ETag") == tag and not response.read()
            assert captured.get(timeout=3)["outcome"] == "ok"

            with get(port, url, method="HEAD") as response:
                assert response.status == 200 and not response.read()
            row = captured.get(timeout=3)
            assert row["outcome"] == "ok" and row["declared_length"] == len(payload)
            assert row["upstream_read_bytes"] == row["downstream_written_bytes"] == 0

            with get(port, url, {"Range": "bytes=999999-"}) as response:
                assert response.status == 416 and not response.read()
            assert captured.get(timeout=3)["outcome"] == "ok"

            monkeypatch.setattr(http_server, "open", lambda src, mode: FaultyFile(open(src, mode)), raising=False)
            with get(port, url + "?token=fixture-secret") as response:
                assert response.status == 200 and int(response.getheader("Content-Length")) == len(payload)
                with pytest.raises(IncompleteRead) as error:
                    response.read()
                assert error.value.partial == payload[:8192]
            row = captured.get(timeout=3)
            assert row["outcome"] == "failed" and row["status"] == 200
            assert row["declared_length"] == len(payload)
            assert row["upstream_read_bytes"] == row["downstream_written_bytes"] == 8192
            assert (row["failure_stage"], row["failure_reason"]) == ("upstream_body", "unexpected_eof")
            assert "fixture-secret" not in str(row)
            assert "stage=source_body reason=unexpected_eof status=200" in caplog.text
            assert "downstream_written_bytes=8192" in caplog.text and "fixture-secret" not in caplog.text

            def unavailable(src, mode):
                raise PermissionError
            monkeypatch.setattr(http_server, "open", unavailable)
            with get(port, url) as response:
                assert response.status == 500
                response.read()
            assert captured.get(timeout=3)["status"] == 500
            assert "stage=source_open reason=PermissionError status=500" in caplog.text


@pytest.mark.parametrize(
    ("write_error", "outcome", "reason"),
    [(BrokenPipeError, "client_cancelled", "client_disconnected"), (TimeoutError, "failed", "timeout")],
)
def test_proxy_separates_read_bytes_from_successful_writes(monkeypatch, write_error, outcome, reason):
    upstream = Mock(length=6, status=200, reason="OK", chunked=False)
    upstream.getheader.side_effect = lambda key, default="": "6" if key == "Content-Length" else default
    upstream.getheaders.return_value = [("Content-Length", "6")]
    upstream.read.side_effect = [b"abc", b"def"]
    conn = Mock()
    conn.getresponse.return_value = upstream
    monkeypatch.setattr(proxy80.http.client, "HTTPConnection", Mock(return_value=conn))
    log = Mock()
    monkeypatch.setattr(proxy80, "write_rec", log)
    handler = proxy80.Handler.__new__(proxy80.Handler)
    handler.headers, handler.command, handler.path = HTTPMessage(), "GET", "/card.unity3d"
    handler.send_response_only = handler.send_header = handler.end_headers = Mock()
    handler.wfile = Mock(write=Mock(side_effect=[3, write_error]))
    handler.do_GET()
    row = log.call_args.args[0]
    assert row["upstream_read_bytes"] == row["declared_length"] == 6
    assert row["downstream_written_bytes"] == 3
    assert (row["outcome"], row["failure_stage"], row["failure_reason"]) == (outcome, "downstream_body", reason)


def test_proxy_upstream_disconnect_before_headers_is_502(monkeypatch):
    request = Mock()
    request.getresponse.side_effect = proxy80.http.client.RemoteDisconnected
    monkeypatch.setattr(proxy80.http.client, "HTTPConnection", Mock(return_value=request))
    log = Mock()
    monkeypatch.setattr(proxy80, "write_rec", log)
    handler = proxy80.Handler.__new__(proxy80.Handler)
    handler.headers, handler.command, handler.path = HTTPMessage(), "GET", "/card.unity3d"
    handler.send_error = Mock()
    handler.do_GET()
    handler.send_error.assert_called_once_with(502, "Upstream unavailable")
    row = log.call_args.args[0]
    assert (row["outcome"], row["failure_stage"], row["failure_reason"]) == (
        "failed", "upstream_headers", "upstream_disconnected",
    )


@pytest.mark.parametrize(("error", "stage"), [(OSError, "read"), (ValueError, "decode_or_parse")])
def test_index_failure_warns_once_per_signature_and_normal_miss_is_quiet(tmp_path, monkeypatch, caplog, error, stage):
    table = tmp_path / "character.json"
    table.write_text("fixture")
    files = StaticFiles(tmp_path / "web", tmp_path / "bundles", tmp_path / "cache")
    derived = files.dynamic_characters
    monkeypatch.setattr(derived, "_table", lambda: table)
    build_index = Mock(side_effect=error)
    monkeypatch.setattr(dynamic_character_assets, "_reverse_index", build_index)
    assert derived._target("chara", "missing.unity3d") is None
    assert derived._target("chara", "missing.unity3d") is None
    assert build_index.call_count == 1
    assert sum(f"character_index_unavailable stage={stage}" in record.message for record in caplog.records) == 1
    table.write_text("updated fixture")
    build_index.side_effect = None
    build_index.return_value = {}
    caplog.clear()
    assert derived._target("chara", "missing.unity3d") is None
    assert not caplog.records


def test_startup_marks_source_checkout_dirty_missing_and_mixed(tmp_path, monkeypatch):
    checkout = tmp_path / "checkout"
    source = checkout / "app" / "main.py"
    related = source.with_name("overlay.py")
    source.parent.mkdir(parents=True)
    source.write_text("fixture")
    related.write_text("wrapper")
    def git(*args):
        return check_output(["git", "-C", str(checkout), *args], text=True).strip()
    git("init", "-q")
    git("add", "app")
    git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture")
    sha = git("rev-parse", "HEAD")
    outside = tmp_path / "outside.py"
    outside.write_text("untracked wrapper")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "not-the-repo"))
    assert main._startup_source_version(str(source), (str(related),)) == (sha, "clean")
    assert main._startup_source_version(str(source), (str(outside),)) == ("unknown", "mixed-source")
    source.write_text("changed")
    assert main._startup_source_version(str(source), ()) == (sha, "dirty")
    other_source = tmp_path / "app" / "main.py"
    other_source.parent.mkdir()
    other_source.write_text("unversioned")
    assert main._startup_source_version(str(other_source), ()) == ("unknown", "git-unavailable")


def test_common_stub_startup_logs_profile_separately(monkeypatch, capsys):
    monkeypatch.setattr(main.config, "load_config", lambda: SimpleNamespace(host="127.0.0.1", port=0))
    monkeypatch.setattr(main.environment, "identity", lambda: {"environment": "local-test", "build_id": "fixture-label"})
    monkeypatch.setattr(main, "build_registry", Mock())
    monkeypatch.setattr(http_server, "serve", lambda *args, **kwargs: Mock())
    source_version = Mock(return_value=("a" * 40, "clean"))
    monkeypatch.setattr(main, "_startup_source_version", source_version)
    main.main([])
    main.main([], local_patrol_assets=True)
    log = capsys.readouterr().out
    assert log.count(f"source_git_sha={'a' * 40} source_git_state=clean profile_build_id='fixture-label'") == 2
    assert source_version.call_count == 2
    assert all(Path(call.args[0]).name == "main.py" for call in source_version.call_args_list)
