"""Download-resume behaviour, tested against a deliberately flaky local server.

The real failure this guards: Hugging Face closed the connection at 80% of a
1.6 GB file and the old loop treated EOF as success.
"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from astra3d.models.install import _download

PAYLOAD = bytes(range(256)) * 8192  # 2 MB, cheap to hash and compare


class _Ctx:
    def __init__(self):
        self.messages = []

    def log(self, message):
        self.messages.append(message)

    def progress(self, pct, message):
        self.messages.append(message)

    def check_cancelled(self):
        return None


def _handler_factory(drop_first: bool):
    seen = {"requests": 0}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep pytest output clean
            return

        def do_GET(self):
            seen["requests"] += 1
            header = self.headers.get("Range")
            start = int(header.split("=", 1)[1].split("-", 1)[0]) if header else 0
            body = PAYLOAD[start:]

            if start:
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{len(PAYLOAD) - 1}/{len(PAYLOAD)}")
            else:
                self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()

            if drop_first and start == 0:
                self.wfile.write(body[: len(body) // 2])
                self.wfile.flush()
                self.close_connection = True
                return
            self.wfile.write(body)

    return Handler, seen


@pytest.fixture
def server():
    Handler, seen = _handler_factory(drop_first=True)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/model.bin", seen
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def whole_server():
    Handler, _ = _handler_factory(drop_first=False)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/model.bin"
    httpd.shutdown()
    httpd.server_close()


def test_short_transfer_resumes_and_completes(tmp_path, server):
    url, seen = server
    target = tmp_path / "model.bin"
    ctx = _Ctx()

    _download(url, target, ctx, "model.bin", expect_bytes=len(PAYLOAD))

    assert target.read_bytes() == PAYLOAD
    assert not target.with_suffix(".bin.part").exists()
    assert seen["requests"] >= 2
    assert any("resuming" in message for message in ctx.messages)


def test_complete_part_is_reused_without_network(tmp_path):
    target = tmp_path / "model.bin"
    part = target.with_suffix(".bin.part")
    part.write_bytes(PAYLOAD)

    _download("http://127.0.0.1:1/never-touched", target, _Ctx(), "model.bin", expect_bytes=len(PAYLOAD))

    assert target.read_bytes() == PAYLOAD
    assert not part.exists()


def test_wrong_size_keeps_part_and_raises(tmp_path, whole_server):
    target = tmp_path / "model.bin"
    part = target.with_suffix(".bin.part")

    with pytest.raises(RuntimeError, match="size mismatch"):
        _download(whole_server, target, _Ctx(), "model.bin", expect_bytes=len(PAYLOAD) + 1)

    assert part.exists()
    assert not target.exists()
    assert part.stat().st_size == len(PAYLOAD)
