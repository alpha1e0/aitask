#!/usr/bin/env bash
# dep-web.sh — 部署服务端入口页到 nginx 站点目录
#
#   root_index.html   -> /var/www/html/index.html            （主入口）
#   report_index.html -> /var/www/html/reports/index.html    （报告模块入口）
#
# 前提：nginx 已按 specs/web.md 配置好站点目录与 /reports/list/ 路由
# 运行：bash dep-web.sh（无参数，源文件取脚本同目录）
set -euo pipefail

WEB_ROOT="/var/www/html"
REPORTS_DIR="$WEB_ROOT/reports"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# 源文件检查：两个入口页必须与脚本同目录
for f in root_index.html report_index.html; do
  if [[ ! -f "$SCRIPT_DIR/$f" ]]; then
    echo "source file not found: $SCRIPT_DIR/$f" >&2
    exit 1
  fi
done

# 目标目录检查：缺失通常说明 nginx 站点目录未初始化，明确报错而非静默创建
for d in "$WEB_ROOT" "$REPORTS_DIR"; do
  if [[ ! -d "$d" ]]; then
    echo "dest dir not found: $d (nginx configured? see specs/web.md)" >&2
    exit 1
  fi
done

# 原子发布：目标目录内建临时文件写完再 mv 覆盖，nginx 不会读到半个文件
deploy() { # deploy <src> <dest-dir> <dest-name>
  local src="$1" dir="$2" name="$3" tmp
  tmp="$(mktemp "$dir/.${name}.XXXXXX")"
  if install -m 0644 "$src" "$tmp" && mv -f "$tmp" "$dir/$name"; then
    echo "deployed: $src -> $dir/$name"
  else
    rm -f "$tmp"
    echo "deploy failed: $src -> $dir/$name" >&2
    return 1
  fi
}

deploy "$SCRIPT_DIR/root_index.html" "$WEB_ROOT" index.html
deploy "$SCRIPT_DIR/report_index.html" "$REPORTS_DIR" index.html
