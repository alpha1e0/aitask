# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""test_mock_server.py —— mock_server.py 的自动化测试。

运行: uv run --script test_mock_server.py

覆盖范围：
- 路由：/ 302、/reports 与 /reports/list 301 补斜杠、未知路径 404
- /reports/ 返回 report_index.html 且注入 livereload 脚本（no-cache）
- /reports/list/ 生成 nginx autoindex JSON（字段/格式/隐藏条目/no-store）
- /reports/<name>.md 正文返回（text/markdown），缺失文件 404
- 路径穿越（../、%2e%2e、%2F）与点开头条目访问被拒绝
- /livereload SSE：文件 mtime 变化后推送 data: reload
- 纯函数：nginx_mtime 格式、build_autoindex、fix_sample_mtimes、inject_livereload
"""

from __future__ import annotations

import json
import os
import re
import socket
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import TestCase

import mock_server  # 与本测试脚本同目录，可直接导入


# ---------- 测试辅助 ----------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """禁止 urllib 自动跟随重定向，便于断言 30x 与 Location。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def status_of(resp) -> int:
    """兼容 HTTPResponse（.status）与 HTTPError（.code）取状态码。"""
    return getattr(resp, "status", None) or resp.code


# ---------- 纯函数单测 ----------

class PureFunctionsTest(TestCase):
    """不依赖网络的纯函数行为。"""

    def test_nginx_mtime_format(self):
        # 2026-12-22 03:25:36 UTC -> nginx autoindex 的 ISO8601 Z 格式
        ts = time.mktime(time.strptime("2026-12-22 11:25:36", "%Y-%m-%d %H:%M:%S"))
        self.assertRegex(mock_server.nginx_mtime(ts), r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

    def test_build_autoindex_fields_and_hidden(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "AIR_2026-01-02.md").write_text("# hi", encoding="utf-8")
            (d / "notes.txt").write_text("x", encoding="utf-8")
            (d / "sub").mkdir()
            (d / ".hidden").write_text("x", encoding="utf-8")  # 点开头条目应被跳过

            items = mock_server.build_autoindex(d)
            by_name = {i["name"]: i for i in items}

            self.assertEqual(set(by_name), {"AIR_2026-01-02.md", "notes.txt", "sub"})
            self.assertEqual(by_name["AIR_2026-01-02.md"]["type"], "file")
            self.assertEqual(by_name["sub"]["type"], "directory")
            self.assertIsInstance(by_name["AIR_2026-01-02.md"]["size"], int)
            # 字段顺序与 nginx 输出一致：mtime/size/name/type
            self.assertEqual(list(by_name["AIR_2026-01-02.md"]),
                             ["mtime", "size", "name", "type"])
            self.assertRegex(by_name["AIR_2026-01-02.md"]["mtime"],
                             r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
            # 文件名升序，与 nginx autoindex 默认一致
            self.assertEqual([i["name"] for i in items], sorted(by_name))

    def test_build_autoindex_missing_dir(self):
        self.assertEqual(mock_server.build_autoindex(Path("Z:/definitely/not/exist")), [])

    def test_fix_sample_mtimes_aligns_to_filename(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            sample = d / "AIR_2020-02-03.md"
            sample.write_text("x", encoding="utf-8")
            other = d / "README.md"  # 非 AIR 命名，不应被改动
            other.write_text("x", encoding="utf-8")
            other_mtime_before = other.stat().st_mtime

            mock_server.fix_sample_mtimes(d)

            expect = time.mktime(time.strptime("2020-02-03 12:00:00", "%Y-%m-%d %H:%M:%S"))
            self.assertAlmostEqual(sample.stat().st_mtime, expect, delta=2)
            self.assertEqual(other.stat().st_mtime, other_mtime_before)

    def test_inject_livereload(self):
        html = "<html><body><p>x</p></body></html>"
        out = mock_server.inject_livereload(html)
        self.assertIn("EventSource", out)
        self.assertLess(out.index("EventSource"), out.rindex("</body>"))  # 注入在 </body> 之前

        out2 = mock_server.inject_livereload("<html><p>x</p></html>")  # 无 </body> 时追加到末尾
        self.assertIn("EventSource", out2)
        self.assertTrue(out2.rstrip().endswith("</script>"))


# ---------- HTTP 路由测试 ----------

class HttpRoutesTest(TestCase):
    """启动随机端口服务器，逐路由断言响应。"""

    @classmethod
    def setUpClass(cls):
        cls.reports_dir = mock_server.DEFAULT_REPORTS_DIR
        mock_server.MockHandler.reports_dir = cls.reports_dir
        mock_server.MockHandler.index_html = mock_server.INDEX_HTML
        mock_server.MockHandler.livereload = True
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), mock_server.MockHandler)
        cls.server.daemon_threads = True
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def get(self, path: str, follow: bool = True, method: str = "GET"):
        """请求并返回 (status, headers, body)；follow=False 时不跟随重定向。"""
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method)
        try:
            opener = (urllib.request.build_opener() if follow
                      else urllib.request.build_opener(_NoRedirect()))
            with opener.open(req, timeout=5) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:  # 4xx/5xx/30x 均以 HTTPError 抛出
            with e:
                return e.code, e.headers, e.read()

    # --- 重定向 ---

    def test_root_redirects_to_reports(self):
        status, headers, _ = self.get("/", follow=False)
        self.assertEqual(status, 302)
        self.assertEqual(headers["Location"], "/reports/")

    def test_no_trailing_slash_301(self):
        status, headers, _ = self.get("/reports", follow=False)
        self.assertEqual(status, 301)
        self.assertEqual(headers["Location"], "/reports/")

        status, headers, _ = self.get("/reports/list", follow=False)
        self.assertEqual(status, 301)
        self.assertEqual(headers["Location"], "/reports/list/")

    # --- 列表页 /reports/ ---

    def test_index_injects_livereload(self):
        status, headers, body = self.get("/reports/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertEqual(headers["Cache-Control"], "no-cache")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        html = body.decode("utf-8")
        self.assertIn("markdown-body", html)                    # 原页面内容仍在
        self.assertIn('new EventSource("/livereload")', html)   # livereload 已注入
        self.assertNotIn("livereload", Path(mock_server.INDEX_HTML).read_text(encoding="utf-8"))

    # --- autoindex JSON ---

    def test_autoindex_endpoint(self):
        status, headers, body = self.get("/reports/list/")
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers["Content-Type"])
        self.assertEqual(headers["Cache-Control"], "no-store")

        items = json.loads(body)
        self.assertIsInstance(items, list)
        expect = {p.name for p in self.reports_dir.iterdir()
                  if not p.name.startswith(".")}
        self.assertEqual({i["name"] for i in items}, expect)
        for item in items:
            self.assertEqual(set(item), {"mtime", "size", "name", "type"})
            self.assertRegex(item["mtime"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        # 报告样例必须在场（排序/详情视图依赖它们）
        self.assertTrue({"AIR_2026-12-22.md", "AIR_2026-12-18.md", "AIR_2026-12-10.md"}
                        <= {i["name"] for i in items})

    # --- Markdown 正文 ---

    def test_markdown_endpoint(self):
        status, headers, body = self.get("/reports/AIR_2026-12-22.md")
        self.assertEqual(status, 200)
        self.assertIn("text/markdown", headers["Content-Type"])
        self.assertIn("# AI Agent", body.decode("utf-8"))

    def test_head_omits_body(self):
        # HEAD 与 GET 同路由，仅省略响应体（curl -I 验证响应头用）
        status, headers, body = self.get("/reports/AIR_2026-12-22.md", method="HEAD")
        self.assertEqual(status, 200)
        self.assertIn("text/markdown", headers["Content-Type"])
        self.assertEqual(body, b"")

    def test_missing_file_404(self):
        status, _, _ = self.get("/reports/NO_SUCH_FILE.md")
        self.assertEqual(status, 404)

    def test_unknown_path_404(self):
        status, _, _ = self.get("/no/such/path")
        self.assertEqual(status, 404)

    # --- 安全：路径穿越 / 隐藏条目 ---

    def test_traversal_blocked(self):
        for path in ("/reports/../CLAUDE.md",
                     "/reports/..%2FCLAUDE.md",
                     "/reports/%2e%2e/mock_server.py",
                     "/reports/.."):
            with self.subTest(path=path):
                status, _, _ = self.get(path)
                self.assertEqual(status, 403, path)

    def test_hidden_entry_not_served(self):
        status, _, _ = self.get("/reports/.hidden")          # 点开头条目直接 404
        self.assertEqual(status, 404)
        status, _, _ = self.get("/reports/.assets/marked.min.js")  # 缓存目录不可直接请求
        self.assertEqual(status, 403)

    # --- CDN 资源路由 ---

    def test_asset_route(self):
        # 本地缓存命中则 200（text/css）；离线未预取时 404，由页面 CDN 回退兜底
        status, headers, _ = self.get("/reports/github-markdown.min.css")
        self.assertIn(status, (200, 404))
        if status == 200:
            self.assertIn("text/css", headers["Content-Type"])

    # --- SSE livereload ---

    def test_livereload_pushes_reload(self):
        target = self.reports_dir / "AIR_2026-12-18.md"
        st = target.stat()
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        try:
            sock.sendall(b"GET /livereload HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            buf = b""
            # 读完响应头与就绪标记（": livereload ready"），确认基线快照已建立。
            # 不等就绪标记直接 utime 会与 handler 建立基线竞态（测试与 server 同进程时必输）
            while b": livereload ready" not in buf:
                buf += sock.recv(4096)
            self.assertIn(b"200", buf.split(b"\r\n")[0])
            self.assertIn(b"text/event-stream", buf)

            os.utime(target, (st.st_atime + 5, st.st_mtime + 5))  # 改 mtime 触发快照变化
            data = sock.recv(4096)
            self.assertIn(b"data: reload", data)
        finally:
            os.utime(target, (st.st_atime, st.st_mtime))  # 还原 mtime，不影响示例排序
            sock.close()


if __name__ == "__main__":
    import unittest
    unittest.main(verbosity=2)
