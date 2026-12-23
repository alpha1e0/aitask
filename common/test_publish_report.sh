#!/usr/bin/env bash
# test_publish_report.sh — publish-report.sh 场景测试
#
# DEST_DIR 硬编码为 /var/www/html/report，测试时用 sed 替换为临时目录运行。
# 覆盖场景：正常发布、同名覆盖、默认目标名、非法文件名、缺源文件、目录缺失。
#
# 运行：bash test_publish_report.sh
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PUBLISH="$SCRIPT_DIR/publish-report.sh"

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
mkdir -p "$WORK/report" "$WORK/src"

# 用临时目录替换脚本中的硬编码 DEST_DIR
sed "s|^DEST_DIR=.*|DEST_DIR=\"$WORK/report\"|" "$PUBLISH" > "$WORK/publish.sh"

# ---------- 场景 1：正常发布（显式指定目标名） ----------
printf '# 报告\n\n内容A\n' > "$WORK/src/AIR_2026-12-23.md"
"$WORK/publish.sh" "$WORK/src/AIR_2026-12-23.md" AIR_2026-12-23.md
assert "正常发布成功" 0 $?
assert_content "发布内容正确" "$WORK/report/AIR_2026-12-23.md" '# 报告

内容A'
assert "权限为 0644" "644" "$(stat -c '%a' "$WORK/report/AIR_2026-12-23.md")"
assert "无临时文件残留" "" "$(find "$WORK/report" -name '.*' -print)"

# ---------- 场景 2：同名覆盖（重新发布） ----------
printf '# 报告\n\n内容B\n' > "$WORK/src/v2.md"
"$WORK/publish.sh" "$WORK/src/v2.md" AIR_2026-12-23.md
assert "同名覆盖成功" 0 $?
assert_content "覆盖后为新内容" "$WORK/report/AIR_2026-12-23.md" '# 报告

内容B'
assert "覆盖后无临时文件残留" "" "$(find "$WORK/report" -name '.*' -print)"

# ---------- 场景 3：默认目标名（取源文件 basename） ----------
printf '# 次日报告\n' > "$WORK/src/AIR_2026-12-24.md"
"$WORK/publish.sh" "$WORK/src/AIR_2026-12-24.md"
assert "默认取源文件名发布成功" 0 $?
assert_content "默认名内容正确" "$WORK/report/AIR_2026-12-24.md" '# 次日报告'

# ---------- 场景 4：非法目标文件名 ----------
for bad in "../evil.md" "sub/x.md" ".hidden.md" "notmd.txt"; do
  "$WORK/publish.sh" "$WORK/src/AIR_2026-12-23.md" "$bad"
  assert "拒绝非法文件名 $bad" 1 $?
done
assert "非法文件名未产生文件" "" "$(find "$WORK/report" -maxdepth 1 -name '*evil*' -o -name '*sub*' -o -name '*hidden*' -o -name '*.txt' -print)"

# ---------- 场景 5：源文件问题 ----------
"$WORK/publish.sh" "$WORK/src/no-such.md" 2>/dev/null
assert "源文件不存在报错" 1 $?
# Git Bash 的 ln -s 默认是复制而非真实符号链接，先确认软链创建成功再断言
MSYS=winsymlinks:nativestrict ln -s "$WORK/src/AIR_2026-12-23.md" "$WORK/src/link.md" 2>/dev/null
if [[ -L "$WORK/src/link.md" ]]; then
  "$WORK/publish.sh" "$WORK/src/link.md" 2>/dev/null
  assert "拒绝软链源文件" 1 $?
else
  echo "SKIP: 拒绝软链源文件（当前环境无法创建真实符号链接）"
fi

# ---------- 场景 6：目标目录缺失 ----------
sed "s|^DEST_DIR=.*|DEST_DIR=\"$WORK/no-such-dir\"|" "$PUBLISH" > "$WORK/publish2.sh"
"$WORK/publish2.sh" "$WORK/src/AIR_2026-12-23.md" 2>/dev/null
assert "目标目录缺失报错" 1 $?

echo ""
if [[ $failed -gt 0 ]]; then
  echo "$failed 项断言失败"
  exit 1
fi
echo "全部断言通过"
