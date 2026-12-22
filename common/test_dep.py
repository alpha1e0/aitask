# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "pathspec>=0.12",
#     "pyyaml>=6.0",
# ]
# ///
"""test_dep.py —— dep.py 的自动化测试。

运行: uv run --script test_dep.py

覆盖范围：
- agents 文件映射（AAP.md/AGENTS.md/CLAUDE.md 三种源、按目标改名放根、优先级）
- 目录映射（claude 与 dsh 两套规则、dsh 跳过 subagents）
- 内置排除（specs.md、app.yaml、doc/specs、changelog.md 等）
- 项目 .gitignore 遵循、dep.include / dep.exclude（含 excluede 笔误兼容）
- 冲突处理（--yes 覆盖、交互跳过/逐个/取消）
- 前置校验（目标位于项目内部、缺少 app.yaml、非法目标类型）
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import dep  # dep.py 与本测试脚本同目录，可直接导入

# 默认 app.yaml 内容（include/exclude 均为空）
APP_YAML = """\
name: 测试应用
version: 0.0.1
description: 用于测试的AAP项目
dep:
  include: []
  exclude: []
"""


def make_project(root: Path, files: dict[str, str],
                 app_yaml: str = APP_YAML) -> Path:
    """在 root 下构造一个最小 AAP 项目（app.yaml + 指定文件），返回项目路径。"""
    root.mkdir(parents=True, exist_ok=True)
    (root / "app.yaml").write_text(app_yaml, encoding="utf-8")
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return root


def run_deploy(project: Path, target: str, dest: Path,
               yes: bool = True, inputs: list[str] | None = None) -> dict:
    """测试辅助：调用 dep.deploy。

    - yes=True 时不涉及交互；
    - inputs 提供交互答案序列（逐个确认时按顺序消费）。
    """
    if inputs is not None:
        answers = iter(inputs)
        input_fn = lambda prompt: next(answers)  # noqa: E731
    else:
        input_fn = lambda prompt: "s"  # noqa: E731  # 不应被调到
    return dep.deploy(project, target, dest, yes=yes, input_fn=input_fn)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ---------- agents 文件映射 ----------

def test_agents_file_mapping():
    """三种 agents 源文件在两个目标下均改名放根，且不残留于 prompts/。"""
    # (源文件名, claude 目标文件名, dsh 目标文件名)
    cases = [
        ("AAP.md", "CLAUDE.md", "AGENTS.md"),
        ("AGENTS.md", "CLAUDE.md", "AGENTS.md"),
        ("CLAUDE.md", "CLAUDE.md", "AGENTS.md"),
    ]
    for src, cc_name, dsh_name in cases:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj = make_project(root / "proj", {f"prompts/{src}": "内容-" + src})
            # claude code：改名为 CLAUDE.md 放根，根目录只有这一个文件
            run_deploy(proj, "claude", root / "cc")
            assert read(root / "cc" / cc_name) == "内容-" + src, f"claude/{src}"
            assert sorted(p.name for p in (root / "cc").iterdir()) == [cc_name], f"claude/{src}"
            # dsh：改名为 AGENTS.md 放根
            run_deploy(proj, "dsh", root / "dsh")
            assert read(root / "dsh" / dsh_name) == "内容-" + src, f"dsh/{src}"
            assert sorted(p.name for p in (root / "dsh").iterdir()) == [dsh_name], f"dsh/{src}"


def test_agents_file_priority():
    """AAP.md > AGENTS.md > CLAUDE.md；低优先级候选被跳过。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        proj = make_project(root / "proj", {
            "prompts/AAP.md": "AAA",
            "prompts/CLAUDE.md": "CCC",
        })
        run_deploy(proj, "claude", root / "out")
        assert read(root / "out" / "CLAUDE.md") == "AAA"  # 取优先级最高的 AAP.md
        assert not (root / "out" / "prompts").exists()  # 两个源文件都不落入 prompts/


def test_no_agents_file_still_deploys():
    """缺少 agents 文件时给出警告但正常部署其余文件。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        proj = make_project(root / "proj", {"README.md": "r"})
        run_deploy(proj, "dsh", root / "out")
        assert read(root / "out" / "README.md") == "r"
        assert not (root / "out" / "AGENTS.md").exists()


def test_root_agents_file_fallback():
    """prompts/ 无 agents 文件时，根目录同名文件兜底并按目标改名，不重复落盘。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        proj = make_project(root / "proj", {"CLAUDE.md": "ROOT"})
        run_deploy(proj, "dsh", root / "out")
        assert read(root / "out" / "AGENTS.md") == "ROOT"
        assert not (root / "out" / "CLAUDE.md").exists()  # 不以原样再部署一份
        run_deploy(proj, "claude", root / "out2")
        assert read(root / "out2" / "CLAUDE.md") == "ROOT"


def test_prompts_agents_beats_root():
    """prompts/ 优先于根目录；根目录 agents 文件不被重复部署。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        proj = make_project(root / "proj", {
            "prompts/AGENTS.md": "PROMPTS",
            "CLAUDE.md": "ROOT",
        })
        run_deploy(proj, "dsh", root / "out")
        assert read(root / "out" / "AGENTS.md") == "PROMPTS"
        assert not (root / "out" / "CLAUDE.md").exists()
        run_deploy(proj, "claude", root / "out2")
        assert read(root / "out2" / "CLAUDE.md") == "PROMPTS"  # prompts/AGENTS.md 改名而来
        assert not (root / "out2" / "prompts").exists()


def test_repo_root_gitignore_respected():
    """仓库根 .gitignore（AAP 项目通常为仓库子目录）对项目内文件同样生效。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / ".gitignore").write_text("raw_data/\nhistory.json\n", encoding="utf-8")
        proj = make_project(root / "ai-app", {
            "prompts/AAP.md": "# app",
            "scripts/a.py": "a",
            "raw_data/x.json": "raw",
            "history.json": "h",
        })
        run_deploy(proj, "dsh", root / "out")
        out = root / "out"
        assert (out / "scripts/a.py").is_file()
        assert not (out / "raw_data").exists()
        assert not (out / "history.json").exists()


# ---------- 目录映射 ----------

# 覆盖全部目录形态的通用测试项目（含内置排除、.gitignore 命中项）
MAPPING_FILES = {
    "prompts/AAP.md": "# app",
    "skills/summarize/SKILL.md": "s",
    "subagents/auditor.md": "a",
    "tools/search/server.py": "t",
    "scripts/fetch_news.py": "f",
    "plugins/tool-x/src/index.ts": "p",
    "doc/specs/需求.md": "old-spec",
    "doc/manual/使用手册.md": "manual",
    "attachments/说明.txt": "attach",
    "specs.md": "spec",
    "changelog.md": "log",
    "raw_data/2026-12-17_raw.json": "raw",
    "history.json": "history",
    ".gitignore": "raw_data/\nhistory.json\n",
}


def test_dir_mapping_claude():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        proj = make_project(root / "proj", MAPPING_FILES)
        run_deploy(proj, "claude", root / "out")
        out = root / "out"
        # 映射到位
        assert read(out / "CLAUDE.md") == "# app"
        assert (out / ".claude/skills/summarize/SKILL.md").is_file()
        assert (out / ".claude/agents/auditor.md").is_file()
        assert (out / "tools/search/server.py").is_file()
        assert (out / "scripts/fetch_news.py").is_file()
        assert (out / "plugins/tool-x/src/index.ts").is_file()
        assert read(out / "doc/manual/使用手册.md") == "manual"
        assert (out / "attachments/说明.txt").is_file()
        # 不应出现的内容：内置排除、.gitignore 命中、被消费的 agents 源文件
        for absent in ["prompts", "doc/specs", "specs.md", "changelog.md",
                       "app.yaml", ".gitignore", "raw_data", "history.json"]:
            assert not (out / absent).exists(), f"不应部署: {absent}"


def test_dir_mapping_dsh():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        proj = make_project(root / "proj", MAPPING_FILES)
        run_deploy(proj, "dsh", root / "out")
        out = root / "out"
        # 映射到位：skills → .dsh/skills，tools → mcp-servers，subagents 跳过
        assert read(out / "AGENTS.md") == "# app"
        assert (out / ".dsh/skills/summarize/SKILL.md").is_file()
        assert (out / "mcp-servers/search/server.py").is_file()
        assert (out / "scripts/fetch_news.py").is_file()
        assert read(out / "doc/manual/使用手册.md") == "manual"
        # 不应出现的内容
        for absent in [".claude", "tools", "subagents",
                       "specs.md", "changelog.md", "raw_data"]:
            assert not (out / absent).exists(), f"不应部署: {absent}"


# ---------- include / exclude ----------

def test_include_only():
    """include 非空时只部署匹配文件；agents 文件豁免仍会部署。"""
    yaml = APP_YAML.replace("include: []", 'include: ["scripts/**"]')
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        proj = make_project(root / "proj", {
            "prompts/AAP.md": "# app",
            "scripts/fetch.py": "f",
            "skills/x/SKILL.md": "s",
            "README.md": "r",
        }, app_yaml=yaml)
        run_deploy(proj, "claude", root / "out")
        out = root / "out"
        assert read(out / "CLAUDE.md") == "# app"  # agents 文件豁免 include 限制
        assert (out / "scripts/fetch.py").is_file()
        for absent in ["skills", "README.md", "prompts"]:
            assert not (out / absent).exists(), f"include 模式下不应部署: {absent}"


def test_exclude():
    """exclude 命中的文件不部署，其余正常部署。"""
    yaml = APP_YAML.replace("exclude: []", 'exclude: ["scripts/secret.py", "*.tmp"]')
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        proj = make_project(root / "proj", {
            "prompts/AAP.md": "# app",
            "scripts/fetch.py": "f",
            "scripts/secret.py": "x",
            "cache.tmp": "c",
        }, app_yaml=yaml)
        run_deploy(proj, "claude", root / "out")
        assert (root / "out" / "scripts/fetch.py").is_file()
        assert not (root / "out" / "scripts/secret.py").exists()
        assert not (root / "out" / "cache.tmp").exists()


def test_exclude_typo_compat():
    """specs.md 示例中的 excluede 笔误被兼容读取。"""
    yaml = APP_YAML.replace("  exclude: []", '  excluede: ["scripts/secret.py"]')
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        proj = make_project(root / "proj", {
            "prompts/AAP.md": "# app",
            "scripts/fetch.py": "f",
            "scripts/secret.py": "x",
        }, app_yaml=yaml)
        run_deploy(proj, "claude", root / "out")
        assert (root / "out" / "scripts/fetch.py").is_file()
        assert not (root / "out" / "scripts/secret.py").exists()


# ---------- 冲突处理 ----------

def test_conflict_yes_overwrites():
    """--yes 时同名文件直接覆盖，统计正确。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        proj = make_project(root / "proj", {
            "prompts/AAP.md": "v1",
            "scripts/a.py": "v1",
        })
        dest = root / "out"
        run_deploy(proj, "claude", dest)  # 第一次部署
        # 修改源后再次部署
        (proj / "prompts/AAP.md").write_text("v2", encoding="utf-8")
        (proj / "scripts/a.py").write_text("v2", encoding="utf-8")
        result = run_deploy(proj, "claude", dest)
        assert result["copied"] == 2 and result["overwritten"] == 2 and result["skipped"] == 0
        assert read(dest / "CLAUDE.md") == "v2"
        assert read(dest / "scripts/a.py") == "v2"


def test_conflict_interactive_skip_all():
    """交互选择跳过全部时，目标保留旧内容。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        proj = make_project(root / "proj", {
            "prompts/AAP.md": "v1",
            "scripts/a.py": "v1",
        })
        dest = root / "out"
        run_deploy(proj, "claude", dest)
        (proj / "prompts/AAP.md").write_text("v2", encoding="utf-8")
        result = run_deploy(proj, "claude", dest, yes=False, inputs=["s"])
        assert result["skipped"] == 2  # 目标已有的 2 个同名文件全部跳过
        assert read(dest / "CLAUDE.md") == "v1"  # 未被覆盖
        assert read(dest / "scripts/a.py") == "v1"


def test_conflict_interactive_per_file():
    """逐个决定：跳过第一个冲突、覆盖第二个冲突。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        proj = make_project(root / "proj", {
            "prompts/AAP.md": "v1",
            "scripts/a.py": "v1",
        })
        dest = root / "out"
        run_deploy(proj, "claude", dest)
        (proj / "prompts/AAP.md").write_text("v2", encoding="utf-8")
        (proj / "scripts/a.py").write_text("v2", encoding="utf-8")
        # 冲突顺序与部署清单一致：CLAUDE.md 在前
        result = run_deploy(proj, "claude", dest, yes=False, inputs=["e", "n", "y"])
        assert result["skipped"] == 1 and result["overwritten"] == 1
        assert read(dest / "CLAUDE.md") == "v1"
        assert read(dest / "scripts/a.py") == "v2"


def test_conflict_cancel():
    """取消部署时不写入任何文件。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        proj = make_project(root / "proj", {"prompts/AAP.md": "v1"})
        dest = root / "out"
        run_deploy(proj, "claude", dest)
        (proj / "prompts/AAP.md").write_text("v2", encoding="utf-8")
        try:
            run_deploy(proj, "claude", dest, yes=False, inputs=["c"])
            raise AssertionError("取消部署应触发 SystemExit")
        except SystemExit:
            pass
        assert read(dest / "CLAUDE.md") == "v1"


# ---------- 前置校验 ----------

def test_dest_inside_project_rejected():
    """目标目录位于项目内部时应拒绝部署（避免自嵌套）。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        proj = make_project(root / "proj", {"prompts/AAP.md": "# app"})
        for bad in [proj / "out", proj]:  # 子目录与项目目录本身
            try:
                dep.deploy(proj, "claude", bad, yes=True)
                raise AssertionError(f"应拒绝部署到 {bad}")
            except SystemExit:
                pass


def test_missing_app_yaml_rejected():
    """缺少 app.yaml 的目录不能作为项目部署。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        proj = root / "proj"
        (proj / "scripts").mkdir(parents=True)
        (proj / "scripts/a.py").write_text("a", encoding="utf-8")
        try:
            dep.deploy(proj, "claude", root / "out", yes=True)
            raise AssertionError("缺少 app.yaml 应触发 SystemExit")
        except SystemExit:
            pass


def test_invalid_target_rejected():
    """非法目标类型应报错。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        proj = make_project(root / "proj", {"prompts/AAP.md": "# app"})
        try:
            dep.deploy(proj, "unknown-agent", root / "out", yes=True)
            raise AssertionError("非法目标类型应抛出 ValueError")
        except ValueError:
            pass


# ---------- 测试入口 ----------

def main() -> int:
    tests = [(name, fn) for name, fn in list(globals().items())
             if name.startswith("test_") and callable(fn)]
    failed = []
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except AssertionError as exc:
            failed.append(name)
            print(f"FAIL {name}: {exc}")
        except Exception as exc:  # 非断言异常同样视为失败
            failed.append(name)
            print(f"ERROR {name}: {type(exc).__name__}: {exc}")
    print(f"\n共 {len(tests)} 个测试，失败 {len(failed)} 个")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
