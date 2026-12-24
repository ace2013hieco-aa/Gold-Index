"""Minimal stdlib Chrome DevTools Protocol client for local UI smoke checks.

Usage (internal QA; not part of the GSI runtime):
  python tools/cdp_client.py eval http://127.0.0.1:8770/ "document.title"
  python tools/cdp_client.py screenshot http://127.0.0.1:8770/ out.png [full|viewport]
  python tools/cdp_client.py section http://127.0.0.1:8770/ "#evidence" out.png
  python tools/cdp_client.py console http://127.0.0.1:8770/
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse


class WebSocket:
    def __init__(self, ws_url: str, timeout: float = 30.0) -> None:
        u = urlparse(ws_url)
        self.sock = socket.create_connection((u.hostname, u.port), timeout=timeout)
        self.sock.settimeout(timeout)
        self.buf = b""
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        path = u.path + (("?" + u.query) if u.query else "")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {u.hostname}:{u.port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode("ascii"))
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("websocket handshake failed")
            head += chunk
        header, rest = head.split(b"\r\n\r\n", 1)
        if b"101" not in header.split(b"\r\n", 1)[0]:
            raise RuntimeError("websocket upgrade rejected: " + header.decode("latin1", "replace"))
        self.buf = rest

    def _read_exact(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(max(65536, n - len(self.buf)))
            if not chunk:
                raise RuntimeError("websocket closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def send(self, text: str) -> None:
        payload = text.encode("utf-8")
        mask = os.urandom(4)
        header = bytearray([0x81])
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", n)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def recv(self) -> str:
        fragments = []
        while True:
            b0, b1 = self._read_exact(2)
            fin = (b0 & 0x80) != 0
            opcode = b0 & 0x0F
            masked = (b1 & 0x80) != 0
            length = b1 & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read_exact(8))[0]
            mask = self._read_exact(4) if masked else None
            payload = self._read_exact(length)
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 0x8:
                raise RuntimeError("websocket closed by server")
            if opcode == 0x9:
                # ping -> pong
                hdr = bytearray([0x8A, 0x80 | len(payload)]) + os.urandom(4)
                self.sock.sendall(bytes(hdr))
                continue
            if opcode in (0x1, 0x0):
                fragments.append(payload)
                if fin:
                    return b"".join(fragments).decode("utf-8", "replace")

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


def find_free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def find_chrome() -> str:
    for cand in (
        os.environ.get("CHROME_PATH"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
    ):
        if cand and Path(cand).exists():
            return cand
    raise SystemExit("Chrome executable not found; set CHROME_PATH")


class CDP:
    def __init__(self, width: int = 1440, height: int = 1000, port: int | None = None) -> None:
        self.port = port or find_free_port()
        self.profile = tempfile.mkdtemp(prefix="gsi-cdp-")
        self.proc = subprocess.Popen(
            [
                find_chrome(),
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                "--no-first-run",
                "--disable-extensions",
                "--hide-scrollbars",
                f"--window-size={width},{height}",
                f"--remote-debugging-port={self.port}",
                f"--user-data-dir={self.profile}",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.time() + 20
        target = None
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/list", timeout=1) as r:
                    targets = json.loads(r.read().decode("utf-8"))
                pages = [t for t in targets if t.get("type") == "page"]
                if pages:
                    target = pages[0]
                    break
            except Exception:
                time.sleep(0.2)
        if not target:
            self.close()
            raise RuntimeError("Chrome CDP endpoint did not start")
        self.ws = WebSocket(target["webSocketDebuggerUrl"])
        self.next_id = 0
        self.events: list[dict] = []
        self.call("Page.enable")
        self.call("Runtime.enable")
        self.call("Log.enable")
        self.call("Network.enable")

    def call(self, method: str, params: dict | None = None, timeout: float = 40.0) -> dict:
        self.next_id += 1
        mid = self.next_id
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        end = time.time() + timeout
        while time.time() < end:
            raw = self.ws.recv()
            msg = json.loads(raw)
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method} failed: {msg['error']}")
                return msg.get("result", {})
            if "method" in msg:
                self.events.append(msg)
        raise TimeoutError(f"CDP {method} timed out")

    def navigate(self, url: str, wait_s: float = 2.0) -> None:
        self.call("Page.navigate", {"url": url})
        deadline = time.time() + 25
        while time.time() < deadline:
            try:
                state = self.eval("document.readyState")
                if state == "complete":
                    break
            except Exception:
                pass
            time.sleep(0.2)
        time.sleep(wait_s)

    def eval(self, expr: str, await_promise: bool = False):
        res = self.call(
            "Runtime.evaluate",
            {"expression": expr, "returnByValue": True, "awaitPromise": await_promise},
        )
        if "exceptionDetails" in res:
            raise RuntimeError("JS exception: " + json.dumps(res["exceptionDetails"])[:800])
        return res.get("result", {}).get("value")

    def wait_for(self, expr: str, timeout: float = 20.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if self.eval(expr):
                    return True
            except Exception:
                pass
            time.sleep(0.25)
        return False

    def console_entries(self) -> list[dict]:
        out = []
        for ev in self.events:
            m = ev.get("method")
            p = ev.get("params", {})
            if m == "Runtime.exceptionThrown":
                out.append({"type": "exception", "text": json.dumps(p.get("exceptionDetails", {}))[:1200]})
            elif m == "Runtime.consoleAPICalled" and p.get("type") in ("error", "warning"):
                out.append({"type": p.get("type"), "text": " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))[:800]})
            elif m == "Log.entryAdded":
                e = p.get("entry", {})
                if e.get("level") in ("error", "warning"):
                    out.append({"type": "log-" + e.get("level"), "text": e.get("text", "")[:500]})
        return out

    def full_metrics(self) -> dict:
        return self.call("Page.getLayoutMetrics").get("cssContentSize") or self.call("Page.getLayoutMetrics").get("contentSize")

    def screenshot(self, path: str, full_page: bool = False, selector: str | None = None) -> None:
        params: dict = {"format": "png"}
        if selector:
            rect = self.eval(
                """(() => { const el = document.querySelector(%s); if (!el) return null; const r = el.getBoundingClientRect();
                return {x: r.left + window.scrollX, y: r.top + window.scrollY, width: r.width, height: r.height}; })()"""
                % json.dumps(selector)
            )
            if not rect:
                raise RuntimeError("selector not found: " + selector)
            params["clip"] = {**rect, "scale": 1}
            params["captureBeyondViewport"] = True
        elif full_page:
            m = self.full_metrics()
            params["clip"] = {"x": 0, "y": 0, "width": m["width"], "height": m["height"], "scale": 1}
            params["captureBeyondViewport"] = True
        data = self.call("Page.captureScreenshot", params)["data"]
        Path(path).write_bytes(base64.b64decode(data))

    def close(self) -> None:
        try:
            self.ws.close()
        except Exception:
            pass
        try:
            self.proc.terminate()
            self.proc.wait(timeout=5)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass
        shutil.rmtree(self.profile, ignore_errors=True)


def main() -> None:
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    mode, url = sys.argv[1], sys.argv[2]
    cdp = CDP()
    try:
        cdp.navigate(url, wait_s=3.0)
        if mode == "eval":
            print(json.dumps(cdp.eval(sys.argv[3]), ensure_ascii=False, indent=1))
        elif mode == "console":
            cdp.wait_for("document.querySelectorAll('#historyBody tr').length > 1 && !document.querySelector('#historyBody').innerText.includes('Loading')", 20)
            print(json.dumps(cdp.console_entries(), ensure_ascii=False, indent=1))
        elif mode == "screenshot":
            cdp.wait_for("document.querySelectorAll('#historyBody tr').length > 1", 20)
            cdp.screenshot(sys.argv[3], full_page=(len(sys.argv) > 4 and sys.argv[4] == "full"))
            print("saved", sys.argv[3])
        elif mode == "section":
            cdp.wait_for("document.querySelectorAll('#historyBody tr').length > 1", 20)
            cdp.screenshot(sys.argv[3], selector=sys.argv[4])
            print("saved", sys.argv[3])
        else:
            raise SystemExit("unknown mode " + mode)
    finally:
        cdp.close()


if __name__ == "__main__":
    main()
