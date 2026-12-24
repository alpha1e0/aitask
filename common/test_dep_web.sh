#!/usr/bin/env bash
# test_dep_web.sh — dep-web.sh 场景测试
#
# WEB_ROOT 硬编码为 /var/www/html，测试时用 sed 替换为临时目录；
# dep-web.sh 从脚本同目录取源文件，因此把两个 html 一并复制到临时目录。
# 覆盖场景：正常部署、重新部署覆盖、reports 目录缺失、web root 缺失、源文件缺失。
#
# 运行：bash test_dep_web.sh
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

failed=0
assert() { # assert <描述> <期望退出码> <实际退出码>
  if [[ "$2" == "$3" ]]; then
    echo "PASS: $1"
  else
    echo "FAIL: $1 (期望退出码 $2, 实际 $3)"
    failed=$((failed + 1))
  fi
}
assert_content() { # assert_content <描述> <文件> <期望内容>
  if [[ -f "$2" && "$(cat "$2")" == "$3" ]]; then
    echo "PASS: $1"
  else
    echo "FAIL: $1"
    failed=$((failed + 1))
  fi
}

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# 搭建模拟站点目录，复制源文件到临时目录（脚本从自身所在目录取源文件）
mkdir -p "$WORK/html/reports"
cp "$SCRIPT_DIR/root_index.html" "$SCRIPT_DIR/report_index.html" "$WORK/"
sed "s|^WEB_ROOT=.*|WEB_ROOT=\"$WORK/html\"|" "$SCRIPT_DIR/dep-web.sh" > "$WORK/dep-web.sh"

# ---------- 场景 1：正常部署 ----------
"$WORK/dep-web.sh"
assert "两个入口页部署成功" 0 $?
assert_content "root 入口部署为 index.html" "$WORK/html/index.html" "$(cat "$SCRIPT_DIR/root_index.html")"
assert_content "报告入口部署为 reports/index.html" "$WORK/html/reports/index.html" "$(cat "$SCRIPT_DIR/report_index.html")"
assert "root index.html 权限 0644" "644" "$(stat -c '%a' "$WORK/html/index.html")"
assert "reports index.html 权限 0644" "644" "$(stat -c '%a' "$WORK/html/reports/index.html")"
assert "无临时文件残留" "" "$(find "$WORK/html" -name '.*' -print)"

# ---------- 场景 2：重新部署覆盖 ----------
printf '<html>updated</html>\n' > "$WORK/root_index.html"
"$WORK/dep-web.sh"
assert "重新部署成功" 0 $?
assert_content "覆盖为更新内容" "$WORK/html/index.html" '<html>updated</html>'
assert "覆盖后无临时文件残留" "" "$(find "$WORK/html" -name '.*' -print)"

# ---------- 场景 3：reports 目录缺失 ----------
rm -rf "$WORK/html/reports"
"$WORK/dep-web.sh" 2>/dev/null
assert "reports 目录缺失报错" 1 $?

# ---------- 场景 4：web root 缺失 ----------
sed "s|^WEB_ROOT=.*|WEB_ROOT=\"$WORK/no-such\"|" "$SCRIPT_DIR/dep-web.sh" > "$WORK/dep-web2.sh"
"$WORK/dep-web2.sh" 2>/dev/null
assert "web root 缺失报错" 1 $?

# ---------- 场景 5：源文件缺失 ----------
rm "$WORK/report_index.html"
"$WORK/dep-web.sh" 2>/dev/null
assert "源文件缺失报错" 1 $?

echo ""
if [[ $failed -gt 0 ]]; then
  echo "$failed 项断言失败"
  exit 1
fi
echo "全部断言通过"
