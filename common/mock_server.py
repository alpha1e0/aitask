#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""mock_server.py —— report_index.html 本地调试服务器（mock nginx）。

运行: uv run mock_server.py
（纯标准库实现，无三方依赖，python mock_server.py 亦可）

启动后浏览器打开 http://127.0.0.1:8010/reports/：

- 列表视图（/reports/）与详情视图（/reports/?f=AIR_xxx.md）均可调试样式
- 编辑 report_index.html 或 mock_reports/ 下任意文件并保存，
  浏览器通过 SSE（/livereload）自动刷新，无需手动 F5
- 往 mock_reports/ 里增删 AIR_yyyy-mm-dd.md 即可改变报告列表，
  mtime 启动时会自动对齐到文件名日期，保证列表排序/展示日期稳定

路由 1:1 模拟 specs/web.md 中的 nginx 行为：

- /                       -> 302 /reports/
- /reports（无斜杠）      -> 301 /reports/（nginx 目录补斜杠行为）
- /reports/list（无斜杠） -> 301 /reports/list/（specs/web.md 中的显式 return 301）
- /reports[/index.html]   -> report_index.html（实时读磁盘，no-cache，注入 livereload）
- /reports/list/          -> autoindex JSON（实时扫描 mock_reports/，no-store）
- /reports/<name>         -> mock_reports/ 下的文件（.md 报告正文 text/markdown）
- /reports/github-markdown.min.css、/reports/marked.min.js
                          -> 优先取 mock_reports/.assets/ 的 CDN 缓存，缺失时 404
                             （report_index.html 自带 CDN 回退逻辑兜底）
- /livereload             -> SSE 事件流，监听文件变化通知浏览器刷新

与真实 nginx 的差异（mock 特性，仅本地调试用）：
- 点开头条目（如 .assets 缓存目录）不进入 autoindex JSON，也不可被直接请求
- AIR_yyyy-mm-dd.md 的 mtime 启动时对齐到文件名日期（真实 nginx 用文件 mtime）
"""

from __future__ import annotations

import argparse
import json
import os
import posixpath
import re
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
INDEX_HTML = BASE_DIR / "report_index.html"        # 被调试的页面
DEFAULT_REPORTS_DIR = BASE_DIR / "mock_reports"    # mock 报告目录
ASSETS_DIRNAME = ".assets"                         # CDN 资源缓存子目录（不进 autoindex）

# report_index.html 引用的静态资源：启动时后台预取缓存，离线则静默失败靠页面 CDN 回退
CDN_ASSETS = {
    "github-markdown.min.css":
        "https://cdn.jsdelivr.net/npm/github-markdown-css@5/github-markdown.min.css",
    "marked.min.js":
        "https://cdn.jsdelivr.net/npm/marked/marked.min.js",
}

LIVERELOAD_PATH = "/livereload"  # SSE 路由
POLL_SECONDS = 0.5               # livereload 文件变化轮询间隔
SAMPLE_NAME_RE = re.compile(r"^AIR_(\d{4}-\d{2}-\d{2})\.md$")

# 按 specs/web.md 中 nginx 的 types 配置映射 Content-Type
CONTENT_TYPES = {
    ".html": "text/html",
    ".css": "text/css",
    ".js": "application/javascript",
    ".md": "text/markdown",
    ".json": "application/json",
}


# ---------- autoindex / livereload 数据 ----------

def nginx_mtime(ts: float) -> str:
    """Unix 时间戳 -> nginx autoindex JSON 的 mtime 格式（UTC ISO8601，秒精度，Z 结尾）。"""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def build_autoindex(reports_dir: Path) -> list[dict]:
    """扫描 reports_dir 生成与 nginx autoindex JSON 一致的列表。

    - 字段与顺序和 nginx 输出一致（mtime/size/name/type）
    - 点开头条目（如 .assets 缓存目录）跳过，保持 JSON 干净
    - 排序与 nginx autoindex 默认一致（文件名升序；前端会按时间重排）
    """
    items: list[dict] = []
    if not reports_dir.is_dir():
        return items
    for p in sorted(reports_dir.iterdir(), key=lambda p: p.name):
        if p.name.startswith("."):
            continue
        try:
            st = p.stat()
        except OSError:
            continue  # 竞态：扫描期间被删除的条目直接跳过
        items.append({
            "mtime": nginx_mtime(st.st_mtime),
            "size": st.st_size,
            "name": p.name,
            "type": "directory" if p.is_dir() else "file",
        })
    return items


def fix_sample_mtimes(reports_dir: Path) -> None:
    """把 AIR_日期.md 的 mtime 对齐到文件名日期（当天 12:00），保证示例列表稳定。

    nginx 下排序用的是文件真实修改时间；本地示例文件的 mtime 随 checkout 变化，
    对齐到文件名日期后 reportTime（mtime 优先）与展示日期一致，列表顺序可预期。
    """
    if not reports_dir.is_dir():
        return
    for p in reports_dir.iterdir():
        m = SAMPLE_NAME_RE.match(p.name)
        if not m:
            continue
        ts = time.mktime(time.strptime(m.group(1) + " 12:00:00", "%Y-%m-%d %H:%M:%S"))
        if abs(p.stat().st_mtime - ts) > 1:
            os.utime(p, (ts, ts))


def watch_snapshot(index_html: Path, reports_dir: Path) -> list[tuple[str, int, int]]:
    """收集被监听条目的 (路径, mtime_ns, size) 快照，供 livereload 对比变化。

    监听范围：report_index.html + mock_reports/ 顶层条目（不含点开头条目）。
    """
    paths = [index_html]
    if reports_dir.is_dir():
        paths += sorted(p for p in reports_dir.iterdir() if not p.name.startswith("."))
    sig: list[tuple[str, int, int]] = []
    for p in paths:
        try:
            st = p.stat()
        except OSError:
            sig.append((str(p), -1, -1))  # 条目暂时消失也视为一种状态
            continue
        sig.append((str(p), st.st_mtime_ns, st.st_size))
    return sig


# ---------- livereload 注入 ----------

LIVERELOAD_SNIPPET = (
    '<!-- mock_server 注入的 livereload（仅本地调试，部署包不含此段） -->\n'
    '<script>new EventSource("/livereload").onmessage = function () { location.reload(); };</script>'
)


def inject_livereload(html: str) -> str:
    """把 livereload 脚本注入 HTML：找 </body>（大小写不敏感）前插入，找不到则追加到末尾。"""
    i = html.lower().rfind("</body>")
    if i < 0:
        return html + "\n" + LIVERELOAD_SNIPPET
    return html[:i] + LIVERELOAD_SNIPPET + "\n" + html[i:]


# ---------- CDN 资源缓存 ----------

def download_assets(assets_dir: Path) -> None:
    """预取 report_index.html 引用的静态资源到本地缓存，供离线使用。

    失败静默：页面 onerror / document.write 的 CDN 回退逻辑兜底。
    """
    assets_dir.mkdir(parents=True, exist_ok=True)
    for name, url in CDN_ASSETS.items():
        dest = assets_dir / name
        if dest.exists():
            continue
        try:
            with urllib.request.urlopen(url, timeout=10) as r:
                dest.write_bytes(r.read())
            print(f"[mock] cached {name}", flush=True)
        except OSError as e:
            print(f"[mock] skip {name}: {e}（离线时由页面 CDN 回退兜底）", flush=True)


# ---------- HTTP Handler ----------

def content_type(name: str) -> str:
    """按文件后缀给出 Content-Type；文本类型补 charset（对应 nginx charset utf-8）。"""
    ctype = CONTENT_TYPES.get(Path(name).suffix.lower(), "application/octet-stream")
    return ctype + "; charset=utf-8" if ctype.startswith("text/") else ctype


class MockHandler(BaseHTTPRequestHandler):
    """把 HTTP 路由映射到本地文件/内存数据，行为对齐 specs/web.md 中的 nginx。"""

    # 运行参数（serve() 启动前赋值；测试也可直接改类属性）
    index_html: Path = INDEX_HTML
    reports_dir: Path = DEFAULT_REPORTS_DIR
    livereload: bool = True

    protocol_version = "HTTP/1.1"  # 长连接；SSE 路由用 Connection: close 收尾
    _head_only: bool = False       # 当前请求是否为 HEAD（仅回响应头）

    def do_GET(self) -> None:
        self._head_only = False
        path = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)

        if path == "/":
            self._redirect("/reports/")
        elif path in ("/reports", "/reports/list"):
            # nginx 对无斜杠目录 301 补斜杠（/reports/list 为 specs/web.md 显式配置）
            self._redirect(path + "/", status=301)
        elif path in ("/reports/", "/reports/index.html"):
            self._send_index()
        elif path == "/reports/list/":
            self._send_autoindex()
        elif path == LIVERELOAD_PATH:
            self._send_livereload()
        elif path.startswith("/reports/"):
            self._send_file(path[len("/reports/"):])
        else:
            self._send_text(404, "404 not found: " + path)

    def do_HEAD(self) -> None:
        """HEAD 与 GET 同路由，仅省略响应体（方便 curl -I 验证响应头）。"""
        self._head_only = True
        try:
            self.do_GET()
        finally:
            self._head_only = False

    def _write_body(self, body: bytes) -> None:
        """写出响应体；HEAD 请求跳过。"""
        if not self._head_only:
            self.wfile.write(body)

    # ---------- 各路由实现 ----------

    def _redirect(self, location: str, status: int = 302) -> None:
        self.send_response(status)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _send_text(self, status: int, text: str,
                   ctype: str = "text/plain; charset=utf-8",
                   extra_headers: list[tuple[str, str]] | None = None) -> None:
        """通用文本响应：显式 Content-Length 以配合 HTTP/1.1 长连接。"""
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        for k, v in (extra_headers or []):
            self.send_header(k, v)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self._write_body(body)

    def _send_index(self) -> None:
        """实时读磁盘返回 report_index.html，改完保存刷新即生效。"""
        try:
            html = self.index_html.read_text(encoding="utf-8")
        except OSError as e:
            self._send_text(404, f"report_index.html 读取失败: {e}")
            return
        if self.livereload:
            html = inject_livereload(html)
        self._send_text(200, html, content_type("index.html"),
                        extra_headers=[("Cache-Control", "no-cache")])

    def _send_autoindex(self) -> None:
        """实时扫描报告目录生成 nginx autoindex JSON（紧凑格式，no-store）。"""
        items = build_autoindex(self.reports_dir)
        body = json.dumps(items, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self._write_body(body)

    def _send_file(self, name: str) -> None:
        """返回 mock_reports/ 下的文件；CDN 资源走 .assets/ 缓存兜底。"""
        # 防路径穿越：只允许单段文件名（与前端 ?f= 校验形成双保险）
        if "/" in name or "\\" in name or ".." in name:
            self._send_text(403, "403 forbidden: " + name)
            return
        target = self.reports_dir / name
        if not target.is_file() and name in CDN_ASSETS:
            target = self.reports_dir / ASSETS_DIRNAME / name  # CDN 缓存兜底
        if target.name.startswith("."):
            self._send_text(404, "404 not found: " + name)     # 隐藏条目不对外
            return
        if not target.is_file():
            self._send_text(404, "404 not found: " + name)
            return
        try:
            body = target.read_bytes()
        except OSError as e:
            self._send_text(500, f"read error: {e}")
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type(target.name))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self._write_body(body)

    def _send_livereload(self) -> None:
        """SSE：持续对比 watch 快照，变化时推 data: reload 通知浏览器刷新。"""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        if self._head_only:
            return  # HEAD：响应头已含 Connection: close，直接结束不进入事件循环
        last = watch_snapshot(self.index_html, self.reports_dir)
        # 就绪标记（":" 开头是 SSE 注释行，浏览器 onmessage 不会触发）：
        # 客户端可据此确认基线快照已建立，再开始改文件，避免竞态
        self.wfile.write(b": livereload ready\n\n")
        self.wfile.flush()
        try:
            while True:
                time.sleep(POLL_SECONDS)
                snap = watch_snapshot(self.index_html, self.reports_dir)
                if snap != last:
                    last = snap
                    self.wfile.write(b"data: reload\n\n")
                    self.wfile.flush()
        except OSError:
            pass  # 浏览器断开（刷新/关页），正常结束


# ---------- 启动入口 ----------

def serve(host: str, port: int, reports_dir: Path = DEFAULT_REPORTS_DIR,
          livereload: bool = True) -> None:
    """启动调试服务器（阻塞直至 Ctrl+C）。port=0 时随机分配端口（测试用）。"""
    reports_dir = Path(reports_dir)
    reports_dir.mkdir(parents=True, exist_ok=True)
    fix_sample_mtimes(reports_dir)

    MockHandler.reports_dir = reports_dir
    MockHandler.livereload = livereload

    # 后台预取 CDN 静态资源，不阻塞启动；离线时静默失败
    threading.Thread(target=download_assets, args=(reports_dir / ASSETS_DIRNAME,),
                     daemon=True).start()

    server = ThreadingHTTPServer((host, port), MockHandler)
    server.daemon_threads = True
    url = f"http://{host}:{server.server_address[1]}/reports/"
    print(f"[mock] 页面     : {INDEX_HTML}", flush=True)
    print(f"[mock] 报告目录 : {reports_dir}", flush=True)
    print(f"[mock] 地址     : {url}", flush=True)
    print("[mock] 编辑文件保存后浏览器自动刷新；Ctrl+C 退出", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[mock] bye", flush=True)
    finally:
        server.server_close()


def main() -> None:
    ap = argparse.ArgumentParser(
        description="report_index.html 本地调试服务器（mock nginx，详见文件头注释）")
    ap.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    ap.add_argument("--port", type=int, default=8010, help="监听端口（默认 8010，0=随机）")
    ap.add_argument("--reports-dir", type=Path, default=DEFAULT_REPORTS_DIR,
                    help=f"mock 报告目录（默认 {DEFAULT_REPORTS_DIR}）")
    ap.add_argument("--no-livereload", action="store_true", help="关闭自动刷新注入")
    args = ap.parse_args()
    serve(args.host, args.port, args.reports_dir, livereload=not args.no_livereload)


if __name__ == "__main__":
    main()
