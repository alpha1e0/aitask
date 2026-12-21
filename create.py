# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""create.py —— AAP（Agent 应用项目）创建脚手架（交互式 CLI）。

子命令：
    uv run --script create.py create <项目名称>        # 在仓库根下创建新 AAP 项目
    uv run --script create.py add-skill <项目名称>     # 为指定项目添加一个 skill
    uv run --script create.py add-subagent <项目名称>  # 为指定项目添加一个 subagent

交互约定：
- app.yaml 与 prompts/AAP.md 默认创建（不询问）；
- scripts/skills/subagents/plugins/doc/attachments 逐项确认（回车默认创建）；
  其中 skills/ 确认后追加询问"是否立即添加第一个 skill"，进入添加 skill 流程；
- 需求文档二选一：单文件 specs.md 或文件夹 doc/specs；
- 元信息一律生成占位模板（name=项目名、version 0.0.1、description 留空），
  由用户事后自行补充；
- skill / subagent 名称要求 kebab-case（dsh 与 claude code 的命名建议）。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# 项目目录名：字母/数字开头，可含中划线、下划线
PROJECT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
# skill / subagent 名称：kebab-case（小写字母/数字，中划线分隔）
SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

# ============ 生成模板 ============

# app.yaml：与 specs.md 2.1 的格式一致，description 留空待补
APP_YAML_TEMPLATE = """\
# {name} Agent 应用元信息
name: {name}
version: 0.0.1
description: ""
dep:
  include: []      # 为空表示部署项目下所有文件（内置排除开发期文件，并遵循.gitignore）
  exclude: []      # 额外排除的文件/目录，匹配规则与.gitignore保持一致
"""

# prompts/AAP.md：agents 文件规范位置（开发态不被工具自动加载，部署时按目标改名放根）
AAP_MD_TEMPLATE = """\
# {name} —— Agent 全局指令

> 本文件为 AAP 项目的 agents 文件（规范位置 prompts/AAP.md，开发态不被工具自动加载）。
> 部署时由 dep.py 按目标改名放根：Claude Code → CLAUDE.md，DSH → AGENTS.md。

## 角色

（在此描述 agent 的角色与业务目标）

## 工作流程

（在此描述核心工作流程与步骤）

## 约束

（在此描述安全与质量红线）
"""

# SKILL.md：frontmatter 的 name/description 为 dsh 与 claude code 的必填项
SKILL_MD_TEMPLATE = """\
---
name: {name}
description: ""
---

# {name}

> Skill 部署后由 Agent 自动发现（Claude Code: .claude/skills/，DSH: .dsh/skills/）。
> 请补充 frontmatter 的 description，说明该 Skill 的用途与触发时机。

## 执行步骤

1. （在此描述执行步骤）
"""

# subagent 定义（Claude Code 形态，部署后位于 .claude/agents/）；
# dsh 侧 Subagent 必须是 Cordis 插件形态，需人工转换
SUBAGENT_MD_TEMPLATE = """\
---
name: {name}
description: ""
# tools: Read, Grep, Glob, Bash   # 可选：限制可用工具，不填则继承全部
# model: inherit                  # 可选：指定模型，不填则继承主会话
---

（在此定义该 Subagent 的职责、输入输出与工作流程）
"""

# specs.md 占位（需求文档单文件形态）
SPECS_MD_TEMPLATE = """\
# {name} 需求文档

（在此描述业务背景、目标与功能需求）
"""


# ============ 交互辅助 ============

def confirm(prompt: str, default: bool = True, input_fn=input) -> bool:
    """y/n 确认，回车取默认值。"""
    suffix = "[Y/n]: " if default else "[y/N]: "
    while True:
        ans = input_fn(f"{prompt} {suffix}").strip().lower()
        if not ans:
            return default
        if ans in ("y", "yes"):
            return True
        if ans in ("n", "no"):
            return False
        print("无效输入，请输入 y 或 n")


def input_name(prompt: str, input_fn=input) -> str | None:
    """循环获取合法的 kebab-case 名称；空输入返回 None 表示取消。"""
    while True:
        value = input_fn(f"{prompt}（kebab-case，如 code-review，空串取消）: ").strip()
        if not value:
            return None
        if SKILL_NAME_RE.match(value):
            return value
        print("名称不合法（需小写字母/数字，中划线分隔），请重新输入")


# ============ 核心流程 ============

def add_skill_flow(project: Path, input_fn=input) -> None:
    """添加 skill 流程：skills/<名称>/SKILL.md + scripts/ 目录。"""
    name = input_name("请输入 skill 名称", input_fn)
    if name is None:
        print("已取消添加 skill")
        return
    skill_dir = project / "skills" / name
    if skill_dir.exists():
        sys.exit(f"错误: skill 已存在: {skill_dir}")
    skill_dir.mkdir(parents=True)          # skills/ 父目录一并创建
    (skill_dir / "scripts").mkdir()
    (skill_dir / "SKILL.md").write_text(
        SKILL_MD_TEMPLATE.format(name=name), encoding="utf-8")
    print(f"已创建 skill: skills/{name}/（SKILL.md、scripts/）")


def add_subagent_flow(project: Path, input_fn=input) -> None:
    """添加 subagent 流程：subagents/<名称>.md（Claude Code 形态）。"""
    sub_dir = project / "subagents"
    if not sub_dir.exists():
        if not confirm("subagents/ 目录不存在，是否创建?", True, input_fn):
            sys.exit("已取消添加 subagent")
        sub_dir.mkdir()
    name = input_name("请输入 subagent 名称", input_fn)
    if name is None:
        print("已取消添加 subagent")
        return
    md_path = sub_dir / f"{name}.md"
    if md_path.exists():
        sys.exit(f"错误: subagent 已存在: {md_path}")
    md_path.write_text(SUBAGENT_MD_TEMPLATE.format(name=name), encoding="utf-8")
    print(f"已创建 subagent: subagents/{name}.md")


def create_project(project: Path, input_fn=input) -> None:
    """在 project 路径创建 AAP 项目骨架，逐项交互确认可选目录。"""
    name = project.name
    if project.exists():
        sys.exit(f"错误: 项目目录已存在: {project}")
    project.mkdir(parents=True)  # 先建项目根目录
    print(f"将在 {project} 创建 AAP 项目「{name}」")
    created: list[str] = []

    # —— 默认创建（不询问）——
    (project / "app.yaml").write_text(APP_YAML_TEMPLATE.format(name=name),
                                      encoding="utf-8")
    created.append("app.yaml")
    prompts_dir = project / "prompts"
    prompts_dir.mkdir(parents=True)
    (prompts_dir / "AAP.md").write_text(AAP_MD_TEMPLATE.format(name=name),
                                        encoding="utf-8")
    created.append("prompts/AAP.md")

    # —— 逐项确认的可选目录 ——
    if confirm("创建 scripts/ 目录?", True, input_fn):
        (project / "scripts").mkdir()
        created.append("scripts/")

    if confirm("创建 skills/ 目录?", True, input_fn):
        (project / "skills").mkdir()
        created.append("skills/")
        if confirm("立即添加第一个 skill?", True, input_fn):
            add_skill_flow(project, input_fn)

    if confirm("创建 subagents/ 目录?", True, input_fn):
        (project / "subagents").mkdir()
        created.append("subagents/")

    if confirm("创建 plugins/ 目录?", True, input_fn):
        (project / "plugins").mkdir()
        created.append("plugins/")

    if confirm("创建 doc/ 目录?", True, input_fn):
        (project / "doc").mkdir()
        created.append("doc/")

    if confirm("创建 attachments/ 目录?", True, input_fn):
        (project / "attachments").mkdir()
        created.append("attachments/")

    # —— 需求文档：单文件 specs.md 或文件夹 doc/specs（specs.md 与 doc/specs 二选一）——
    while True:
        ans = input_fn(
            "需求文档形式 [1]单文件 specs.md / [2]文件夹 doc/specs（回车默认1）: ").strip()
        if ans in ("", "1"):
            (project / "specs.md").write_text(
                SPECS_MD_TEMPLATE.format(name=name), encoding="utf-8")
            created.append("specs.md")
            break
        if ans == "2":
            (project / "doc" / "specs").mkdir(parents=True, exist_ok=True)
            created.append("doc/specs/")
            break
        print("无效输入，请输入 1 或 2")

    # —— 汇总输出 ——
    print(f"\n项目「{name}」创建完成，包含：")
    for item in created:
        print(f"  {item}")
    print(f"后续部署: uv run --script dep.py {name} -t dsh -f <目标路径>")


# ============ CLI 入口 ============

def require_project(project: Path) -> None:
    """校验目标路径是有效的 AAP 项目（须含 app.yaml），否则终止。"""
    if not (project / "app.yaml").is_file():
        sys.exit(f"错误: 不是有效的 AAP 项目（缺少 app.yaml）: {project}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="create.py",
        description="交互式创建 AAP 项目、为指定项目创建 skill / subagent",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_create = sub.add_parser("create", help="创建新 AAP 项目（仓库根下的目录）")
    p_create.add_argument("name", help="项目名称（同时作为目录名）")

    p_skill = sub.add_parser("add-skill", help="为指定项目添加一个 skill")
    p_skill.add_argument("name", help="目标项目名称（仓库根下的目录名）")

    p_sub = sub.add_parser("add-subagent", help="为指定项目添加一个 subagent")
    p_sub.add_argument("name", help="目标项目名称（仓库根下的目录名）")

    args = parser.parse_args(argv)

    # 项目名称合法性（同时即目录名）
    if not PROJECT_NAME_RE.match(args.name):
        sys.exit(f"错误: 项目名称不合法（字母/数字开头，可含中划线、下划线）: {args.name}")

    # 项目统一创建在本脚本所在仓库根下
    project = Path(__file__).resolve().parent / args.name

    if args.command == "create":
        create_project(project)
    elif args.command == "add-skill":
        require_project(project)
        add_skill_flow(project)
    elif args.command == "add-subagent":
        require_project(project)
        add_subagent_flow(project)
    return 0


if __name__ == "__main__":
    sys.exit(main())
