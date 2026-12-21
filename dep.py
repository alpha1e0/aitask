# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "pathspec>=0.12",
#     "pyyaml>=6.0",
# ]
# ///
"""dep.py —— AAP（Agent 应用项目）部署脚本。

根据 AAP 项目根目录的 app.yaml 元信息，将项目文件按目标 Agent 的
工作目录约定部署到 -f 指定的位置。

用法：
    uv run --script dep.py <项目目录> -t <目标类型> -f <目标路径> [选项]

示例：
    uv run --script dep.py ai-research -t dsh -f /home/tom/ai-research
    uv run --script dep.py ai-research -t claude -f ../my-claude-workspace

行为要点：
- include 为空时默认部署项目下所有文件；内置排除开发期文件
  （app.yaml、specs.md、doc/specs/、changelog.md、.gitignore 等），
  并遵循项目 .gitignore；dep.exclude 可叠加排除。
- agents 文件（prompts/ 或项目根目录下的 AAP.md、AGENTS.md、CLAUDE.md，
  按此顺序取优先级最高者）不受 include/exclude 与 .gitignore 影响，
  始终按目标改名为 CLAUDE.md / AGENTS.md 放根。
- 目标已存在同名文件时交互确认（--yes 可跳过确认直接覆盖）；
  目标中其余已有文件保持不变。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

import pathspec
import yaml

# ============ 目标类型定义 ============

# -t 参数别名（统一转小写比较）→ 内部目标标识
TARGET_ALIASES = {
    "dsh": "dsh",
    "deepseek-harness": "dsh",
    "deepseek": "dsh",
    "claude": "claude",
    "claude-code": "claude",
    "cc": "claude",
}
# 目标类型的显示名
TARGET_LABELS = {
    "dsh": "DeepSeek Harness (dsh)",
    "claude": "Claude Code",
}

# agents 文件候选路径，优先级从高到低（同时存在多个时取优先级最高者）。
# 规范位置是 prompts/（开发态建议用 AAP.md 命名，避免被开发工具识别加载）；
# 项目根目录下的同名文件作为兜底（如开发态为方便工具识别而放在根目录时）。
AGENTS_SOURCE_CANDIDATES = (
    "prompts/AAP.md", "AAP.md",
    "prompts/AGENTS.md", "AGENTS.md",
    "prompts/CLAUDE.md", "CLAUDE.md",
)
# agents 文件部署到目标根目录时按目标类型改名
AGENTS_TARGET_NAME = {"dsh": "AGENTS.md", "claude": "CLAUDE.md"}

# ============ 文件筛选规则 ============

# 内置排除模式（gitwildmatch 语法，与 .gitignore 规则一致）：开发期文件不进入部署产物
BUILTIN_EXCLUDES = [
    ".git/",
    ".gitignore",
    "app.yaml",
    "specs.md",
    "doc/specs/",       # 需求文档仅开发态使用
    "changelog.md",
    "__pycache__/",
    "*.py[cod]",
]

# ============ 目录映射规则 ============

# 目录级映射表：AAP 源一级目录 → 目标工作目录内的路径前缀。
# 未在表中的一级目录（含根目录散落文件）原样部署。
DIR_MAP = {
    "claude": {
        "skills": ".claude/skills",
        "subagents": ".claude/agents",
        "tools": "tools",
        "scripts": "scripts",
        "plugins": "plugins",
        "prompts": "prompts",
        "doc": "doc",
        "attachments": "attachments",
    },
    "dsh": {
        "skills": ".dsh/skills",
        "tools": "mcp-servers",
        "scripts": "scripts",
        "plugins": "plugins",
        "prompts": "prompts",
        "doc": "doc",
        "attachments": "attachments",
        # 注：dsh 的 subagents 无法直接映射，见 DROP_DIRS
    },
}

# 整目录不部署的源目录（按目标类型）。
# dsh 的工具与 Subagent 必须是 Cordis 插件（TS 源码）形态，
# AAP 的 md 定义无法直接生效，故不映射，由人工迁移。
DROP_DIRS = {"claude": set(), "dsh": {"subagents"}}


# ============ 基础工具函数 ============

def normalize_target(value: str) -> str:
    """归一化 -t 参数（别名转内部标识），未知类型报 argparse 错误。"""
    key = value.strip().lower()
    if key not in TARGET_ALIASES:
        raise argparse.ArgumentTypeError(
            f"不支持的部署类型 {value!r}，可选: dsh/deepseek-harness、claude/claude-code"
        )
    return TARGET_ALIASES[key]


def load_app_yaml(project: Path) -> dict:
    """读取并校验 app.yaml，返回解析后的字典；失败时终止部署。"""
    path = project / "app.yaml"
    if not path.is_file():
        sys.exit(f"错误: 项目目录缺少 app.yaml: {path}")
    try:
        # utf-8-sig 兼容带 BOM 的文件
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}
    except yaml.YAMLError as exc:
        sys.exit(f"错误: app.yaml 解析失败（注意缩进必须用空格，不能用 Tab）: {exc}")
    if not isinstance(data, dict):
        sys.exit("错误: app.yaml 顶层必须是键值映射")
    for key in ("name", "version"):
        if not data.get(key):
            sys.exit(f"错误: app.yaml 缺少必填字段 {key}")
    dep = data.get("dep")
    if dep is not None and not isinstance(dep, dict):
        sys.exit("错误: app.yaml 的 dep 字段必须是键值映射")
    return data


def dep_patterns(app: dict) -> tuple[list[str], list[str]]:
    """取出 dep.include / dep.exclude 模式列表。

    兼容 specs.md 示例中把 exclude 误写为 excluede 的情况（提示后兼容读取）。
    """
    dep = app.get("dep") or {}
    include = [str(p) for p in (dep.get("include") or [])]
    exclude = [str(p) for p in (dep.get("exclude") or [])]
    if not exclude and dep.get("excluede"):
        exclude = [str(p) for p in dep["excluede"]]
        print("提示: app.yaml 使用的 excluede 为拼写笔误，规范拼写为 exclude，本次已兼容读取")
    return include, exclude


def collect_files(project: Path) -> list[str]:
    """收集项目下所有文件的相对路径（posix 风格，已排序），跳过 .git 目录。"""
    files = []
    for path in sorted(project.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(project).as_posix()
        if ".git" in rel.split("/"):
            continue
        files.append(rel)
    return files


def select_files(files: list[str], include: list[str], exclude: list[str],
                 project: Path) -> list[str]:
    """按内置排除、项目 .gitignore、dep.include/exclude 筛选待部署文件。

    - include 非空时：仅保留匹配任一 include 模式的文件；
    - include 为空时：默认全部保留；
    - 内置排除、dep.exclude、项目 .gitignore 命中的文件一律排除；
    - agents 文件（prompts/AAP.md 等）是部署核心，豁免所有筛选。
    匹配语法与 .gitignore 一致（gitwildmatch）。
    """
    agents_paths = set(AGENTS_SOURCE_CANDIDATES)
    exc_spec = pathspec.GitIgnoreSpec.from_lines(
        "gitwildmatch", list(BUILTIN_EXCLUDES) + list(exclude))
    inc_spec = (pathspec.GitIgnoreSpec.from_lines("gitwildmatch", include)
                if include else None)
    # 项目自身 .gitignore：匹配项目内相对路径
    git_spec = None
    gitignore = project / ".gitignore"
    if gitignore.is_file():
        git_spec = pathspec.GitIgnoreSpec.from_lines(
            "gitwildmatch", gitignore.read_text(encoding="utf-8-sig").splitlines())
    # 仓库根 .gitignore（AAP 项目通常是本仓库的子目录）：git 会将其作用于子目录，
    # 故对 "项目名/相对路径" 做匹配（无斜杠模式可命中任意层级，语义与 git 一致）
    root_spec = None
    root_gitignore = project.parent / ".gitignore"
    if root_gitignore.is_file():
        root_spec = pathspec.GitIgnoreSpec.from_lines(
            "gitwildmatch", root_gitignore.read_text(encoding="utf-8-sig").splitlines())

    selected = []
    for rel in files:
        if rel in agents_paths:
            selected.append(rel)  # agents 文件豁免筛选
            continue
        if inc_spec is not None and not inc_spec.match_file(rel):
            continue
        if exc_spec.match_file(rel):
            continue
        if git_spec is not None and git_spec.match_file(rel):
            continue
        if root_spec is not None and root_spec.match_file(f"{project.name}/{rel}"):
            continue
        selected.append(rel)
    return selected


def map_rel_path(rel: str, target: str) -> str | None:
    """AAP 项目内相对路径 → 目标工作目录内相对路径。

    返回 None 表示该路径不部署到当前目标（如 dsh 的 subagents/）。
    """
    head, _, rest = rel.partition("/")
    if head in DROP_DIRS[target]:
        return None
    prefix = DIR_MAP[target].get(head)
    if prefix is None:
        return rel  # 未在映射表中的一级目录及根目录散落文件：原样部署
    return f"{prefix}/{rest}"


# ============ 部署流程 ============

def build_plan(project: Path, files: list[str], target: str,
               dest: Path) -> tuple[list[tuple[Path, Path]], list[str]]:
    """生成拷贝清单 [(源绝对路径, 目标绝对路径)] 与提示信息列表。

    agents 文件按映射表改名放根；同名的低优先级 agents 文件跳过并提示。
    """
    notices = []
    plan = []
    # 找出 agents 文件候选（按 AGENTS_SOURCE_CANDIDATES 的优先级顺序）
    present = set(files)
    candidates = [rel for rel in AGENTS_SOURCE_CANDIDATES if rel in present]
    chosen = candidates[0] if candidates else None
    if chosen:
        plan.append((project / chosen, dest / AGENTS_TARGET_NAME[target]))
        notices.append(f"agents 文件: {chosen} → {AGENTS_TARGET_NAME[target]}（放根目录）")
        if len(candidates) > 1:
            notices.append(f"agents 文件候选 {'、'.join(candidates)}，按优先级取 {chosen}")
    else:
        notices.append("警告: 未找到 agents 文件（prompts/ 或项目根目录下的 "
                       "AAP.md、AGENTS.md、CLAUDE.md），目标将缺少全局指令文件")

    dropped = []
    for rel in files:
        if rel == chosen:
            continue  # agents 文件已按改名规则单独入清单
        if chosen is not None and rel in candidates:
            continue  # 其余 agents 文件候选：不重复部署（已在汇总提示中说明）
        mapped = map_rel_path(rel, target)
        if mapped is None:
            dropped.append(rel)
            continue
        plan.append((project / rel, dest / mapped))
    if dropped:
        notices.append(f"跳过 {'、'.join(sorted(DROP_DIRS[target]))} 目录共 {len(dropped)} 个文件"
                       "（该目标要求以 Cordis 插件形态提供，无法直接映射，请人工迁移）")
    return plan, notices


def resolve_conflicts(plan: list[tuple[Path, Path]], yes: bool, input_fn,
                      dest: Path) -> tuple[list[tuple[Path, Path]], list[tuple[Path, Path]]]:
    """处理目标目录同名文件冲突，返回 (待拷贝清单, 跳过清单)。

    - yes=True：直接覆盖全部；
    - 否则交互确认：[o]覆盖全部 / [s]跳过全部 / [e]逐个决定 / [c]取消部署；
    - 非交互终端且未加 --yes 时终止，提示使用 --yes。
    """
    if yes:
        return list(plan), []
    conflicts = [(src, dst) for src, dst in plan if dst.exists()]
    if not conflicts:
        return list(plan), []

    print(f"\n目标目录已存在 {len(conflicts)} 个同名文件：")
    for _, dst in conflicts[:20]:
        print(f"  {dst.relative_to(dest)}")
    if len(conflicts) > 20:
        print(f"  ...等共 {len(conflicts)} 个")
    if input_fn is input and not sys.stdin.isatty():
        sys.exit("错误: 当前为非交互环境，无法确认冲突；请加 --yes 直接覆盖")

    while True:
        ans = input_fn("处理方式 [o]覆盖全部 / [s]跳过全部 / [e]逐个决定 / [c]取消: ").strip().lower()
        if ans == "o":
            return list(plan), []
        if ans == "s":
            return [(s, d) for s, d in plan if not d.exists()], conflicts
        if ans == "e":
            keep, skipped = [], []
            for src, dst in conflicts:
                if input_fn(f"覆盖 {dst.relative_to(dest)}? [y/N]: ").strip().lower() == "y":
                    keep.append((src, dst))
                else:
                    skipped.append((src, dst))
            keep += [(s, d) for s, d in plan if not d.exists()]
            return keep, skipped
        if ans == "c":
            sys.exit("已取消部署")
        print("无效输入，请输入 o / s / e / c")


def copy_plan(plan: list[tuple[Path, Path]]) -> tuple[int, int]:
    """执行文件拷贝，返回 (复制数, 其中覆盖已有文件数)。"""
    copied = overwritten = 0
    for src, dst in plan:
        if dst.is_dir():
            print(f"警告: 目标 {dst} 已存在同名目录，跳过该文件")
            continue
        existed = dst.exists()
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)  # copy2 保留元数据（mtime 等）
        copied += 1
        if existed:
            overwritten += 1
    return copied, overwritten


def init_git(dest: Path) -> None:
    """在目标目录执行 git init（specs.md 建议工作区根目录作为 git 仓库）。"""
    if (dest / ".git").exists():
        print("目标已是 git 仓库，跳过 git init")
        return
    try:
        result = subprocess.run(["git", "init"], cwd=dest,
                                capture_output=True, text=True)
        if result.returncode == 0:
            print(f"已执行 git init: {dest}")
        else:
            print(f"警告: git init 失败: {(result.stderr or '').strip()}")
    except FileNotFoundError:
        print("警告: 未找到 git 命令，跳过 git init")


def deploy(project: Path, target: str, dest: Path, yes: bool = False,
           git_init: bool = False, input_fn=None) -> dict:
    """执行完整部署流程，返回统计 {copied, overwritten, skipped}。"""
    input_fn = input_fn or input
    # 直接调用 deploy 时也支持别名
    target = TARGET_ALIASES.get(str(target).strip().lower(), target)
    if target not in DIR_MAP:
        raise ValueError(f"不支持的部署类型: {target}")

    project = Path(project).resolve()
    dest = Path(dest).resolve()
    # 前置校验
    if not project.is_dir():
        sys.exit(f"错误: 项目目录不存在: {project}")
    if not (project / "app.yaml").is_file():
        sys.exit(f"错误: 项目缺少 app.yaml: {project / 'app.yaml'}")
    if dest.exists() and not dest.is_dir():
        sys.exit(f"错误: 部署目标已存在且不是目录: {dest}")
    if dest == project or project in dest.parents:
        sys.exit("错误: 部署目标不能是项目目录本身或其子目录")

    app = load_app_yaml(project)
    include, exclude = dep_patterns(app)
    selected = select_files(collect_files(project), include, exclude, project)
    plan, notices = build_plan(project, selected, target, dest)

    # 打印部署计划
    print(f"部署应用: {app['name']} v{app['version']}（{project.name}）")
    print(f"目标类型: {TARGET_LABELS[target]}  目标目录: {dest}")
    for note in notices:
        print(f"  · {note}")
    heads = sorted({rel.split("/", 1)[0] for rel in selected if "/" in rel})
    if heads:
        print("目录映射:")
        for head in heads:
            if head in DROP_DIRS[target]:
                shown = "(不部署)"
            else:
                shown = DIR_MAP[target].get(head, head)
            print(f"  {head}/ → {shown}")
    print(f"待部署文件: {len(plan)} 个")
    if not plan:
        sys.exit("错误: 没有可部署的文件，请检查 app.yaml 的 include/exclude 配置")

    # 冲突确认 + 拷贝
    dest.mkdir(parents=True, exist_ok=True)
    keep, skipped = resolve_conflicts(plan, yes, input_fn, dest)
    copied, overwritten = copy_plan(keep)
    if git_init:
        init_git(dest)

    print(f"\n部署完成: 复制 {copied} 个文件（覆盖已有 {overwritten} 个），"
          f"跳过冲突 {len(skipped)} 个；目标中其余已有文件保持不变")
    return {"copied": copied, "overwritten": overwritten, "skipped": len(skipped)}


# ============ CLI 入口 ============

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="dep.py",
        description="将 AAP（Agent 应用项目）按 app.yaml 部署到目标 Agent 工作目录",
        epilog="示例: uv run --script dep.py ai-research -t dsh -f /home/tom/ai-research",
    )
    parser.add_argument("project", help="AAP 项目目录（仓库下的子目录，须包含 app.yaml）")
    parser.add_argument("-t", "--target", required=True, type=normalize_target,
                        help="部署目标类型: dsh/deepseek-harness 或 claude/claude-code")
    parser.add_argument("-f", "--dest", required=True,
                        help="目标工作目录路径（可相对路径，不存在会自动创建）")
    parser.add_argument("-y", "--yes", action="store_true",
                        help="跳过冲突交互确认，同名文件直接覆盖")
    parser.add_argument("--git-init", action="store_true",
                        help="部署完成后在目标目录执行 git init")
    args = parser.parse_args(argv)

    deploy(Path(args.project), args.target, Path(args.dest),
           yes=args.yes, git_init=args.git_init)
    return 0


if __name__ == "__main__":
    sys.exit(main())
