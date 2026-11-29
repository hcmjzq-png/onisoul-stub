import io
import json
from unittest.mock import Mock, patch

import pytest

from tools import launch_wave6 as launcher


class Response(io.BytesIO):
    def __init__(self, status, content_type, body):
        super().__init__(body)
        self.status = status
        self.content_type = content_type

    def getheader(self, name, default):
        assert name == "Content-Type"
        return self.content_type or default


HEALTHY = {"service": "onisoul-stub", "status": "up", "environment": "local-test", "instance_id": "local-demo"}


@pytest.fixture
def client_root(tmp_path):
    (tmp_path / "wave6-local.json").write_text(json.dumps({"instance_id": "local-demo"}), encoding="utf-8")
    (tmp_path / "OniSoulWindow.exe").touch()
    (tmp_path / "legacy720.exe").touch()
    return tmp_path


@pytest.mark.parametrize(("status", "mime", "body", "message"), [
    (502, "text/html", b"<html>Bad Gateway</html>", "HTTP 502"),
    (200, "text/html", b"<html>Bad Gateway</html>", "未返回 JSON"),
    (200, "application/json", b"not-json", "JSON 无效"),
    (200, "application/json", b"[]", "未确认服务可用"),
    (200, "application/json", json.dumps({**HEALTHY, "instance_id": "other"}).encode(), "实例身份不符"),
    (200, "application/json", json.dumps({**HEALTHY, "environment": "cloud"}).encode(), "实例身份不符"),
])
def test_check_only_returns_nonzero_with_chinese_error(client_root, capsys, status, mime, body, message):
    connection = Mock()
    response = Response(status, mime, body)
    if status != 200 or mime != "application/json":
        response.read = Mock(side_effect=AssertionError("body must not be parsed"))
    connection.getresponse.return_value = response
    with (patch.object(launcher.http.client, "HTTPConnection", return_value=connection),
          patch.object(launcher.subprocess, "Popen") as launch):
        assert launcher.main(["--check-only"], root=client_root) == 1
    error = capsys.readouterr().err
    assert message in error
    assert "JSONDecodeError" not in error
    assert message in (client_root / "本地测试-启动错误.log").read_text(encoding="utf-8")
    connection.close.assert_called_once()
    launch.assert_not_called()


def test_check_only_succeeds_without_starting_a_process(client_root):
    connection = Mock()
    connection.getresponse.return_value = Response(
        200, "application/json; charset=utf-8", json.dumps(HEALTHY).encode())
    with (patch.object(launcher.http.client, "HTTPConnection", return_value=connection) as connect,
          patch.object(launcher.subprocess, "Popen") as launch):
        assert launcher.main(["--check-only", "legacy720"], root=client_root) == 0
    connect.assert_called_once_with("127.0.0.1", 80, timeout=5)
    connection.request.assert_called_once_with("GET", "/client/status")
    launch.assert_not_called()
