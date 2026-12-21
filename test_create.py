# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "pyyaml>=6.0",
# ]
# ///
"""test_create.py —— create.py 的自动化测试。

运行: uv run --script test_create.py

覆盖范围：
- create：全默认（含第一个 skill 流程）、最小化（全部拒绝 + specs 文件夹）
- 项目已存在拒绝、项目名/kebab-case 名称校验
- add-skill：非法名称重试、重复 skill 拒绝、项目缺失校验
- add-subagent：目录自动创建、重复拒绝、拒绝创建目录时取消、空名称取消
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import yaml

import create  # create.py 与本测试脚本同目录，可直接导入

# create_project 的交互顺序：
# scripts / skills / 第一个skill / skill名称 / subagents / plugins / doc / attachments / specs
ALL_DEFAULT_WITH_SKILL = ["", "", "", "daily-report", "", "", "", "", ""]
ALL_MINIMAL = ["n", "n", "n", "n", "n", "n", "2"]  # 全部拒绝 + specs 选文件夹


def make_input(answers: list[str]):
    """构造注入的交互输入函数；答案耗尽时使测试失败（暴露流程错位）。"""
    it = iter(answers)

    def fn(prompt: str = "") -> str:
        try:
            return next(it)
        except StopIteration:
            raise AssertionError(f"交互答案不足，提示为: {prompt}")

    return fn


def make_project(name: str = "my-app", answers: list[str] | None = None) -> Path:
    """在临时目录下用 create_project 生成项目（默认走最小化流程）。"""
    return make_project_in(tempfile.mkdtemp(), name, answers)


def make_project_in(root: str, name: str, answers: list[str] | None) -> Path:
    project = Path(root) / name
    create.create_project(project, input_fn=make_input(answers or ALL_MINIMAL))
    return project


def parse_frontmatter(path: Path) -> dict:
    """解析 markdown 的 YAML frontmatter 并断言格式正确。"""
    parts = path.read_text(encoding="utf-8").split("---", 2)
    assert parts[0].strip() == "", f"文件应以 frontmatter 开头: {path}"
    meta = yaml.safe_load(parts[1])
    assert isinstance(meta, dict), f"frontmatter 应为 YAML 映射: {path}"
    return meta


def expect_exit(fn, *args, **kwargs):
    """断言调用触发 SystemExit。"""
    try:
        fn(*args, **kwargs)
    except SystemExit:
        return
    raise AssertionError(f"应触发 SystemExit: {fn.__name__}")


# ---------- create ----------

def test_create_all_defaults_with_first_skill():
    with tempfile.TemporaryDirectory() as td:
        project = make_project_in(td, "my-app", ALL_DEFAULT_WITH_SKILL)
        # 默认创建项全部就位
        assert (project / "app.yaml").is_file()
        assert (project / "prompts/AAP.md").is_file()
        for d in ["scripts", "skills", "subagents", "plugins", "doc", "attachments"]:
            assert (project / d).is_dir(), f"缺少目录: {d}"
        # specs 默认单文件
        assert (project / "specs.md").is_file()
        # app.yaml 元信息正确且可解析
        meta = yaml.safe_load((project / "app.yaml").read_text(encoding="utf-8"))
        assert meta["name"] == "my-app" and meta["version"] == "0.0.1"
        assert meta["dep"]["include"] == [] and meta["dep"]["exclude"] == []
        # 第一个 skill 流程产物
        skill_md = project / "skills/daily-report/SKILL.md"
        assert skill_md.is_file()
        assert (project / "skills/daily-report/scripts").is_dir()
        fm = parse_frontmatter(skill_md)
        assert fm["name"] == "daily-report" and fm["description"] == ""


def test_create_minimal_specs_folder():
    with tempfile.TemporaryDirectory() as td:
        project = make_project_in(td, "my-app", ALL_MINIMAL)
        assert (project / "app.yaml").is_file()
        assert (project / "prompts/AAP.md").is_file()
        # specs 选文件夹形态 → doc/specs/ 创建，specs.md 不创建
        assert (project / "doc/specs").is_dir()
        assert not (project / "specs.md").exists()
        # 其余可选目录均未创建
        for d in ["scripts", "skills", "subagents", "plugins", "attachments"]:
            assert not (project / d).exists(), f"不应创建: {d}"


def test_create_existing_project_rejected():
    with tempfile.TemporaryDirectory() as td:
        project = make_project_in(td, "my-app", ALL_MINIMAL)
        expect_exit(create.create_project, project, input_fn=make_input([]))


def test_project_name_validation():
    # 合法：字母/数字开头，可含中划线、下划线
    for ok in ["ai-research", "ai_research", "app2", "A1"]:
        assert create.PROJECT_NAME_RE.match(ok), f"应合法: {ok}"
    # 非法：空串、特殊字符、开头为中划线/下划线
    for bad in ["", "-x", "_x", "a b", "a/b"]:
        assert not create.PROJECT_NAME_RE.match(bad), f"应非法: {bad}"
    # skill / subagent 名称：kebab-case
    for ok in ["code-review", "a", "v2-run"]:
        assert create.SKILL_NAME_RE.match(ok), f"应合法: {ok}"
    for bad in ["", "A", "my_skill", "-x", "a--b", "中文"]:
        assert not create.SKILL_NAME_RE.match(bad), f"应非法: {bad}"


# ---------- add-skill ----------

def test_add_skill_flow_invalid_name_retried():
    with tempfile.TemporaryDirectory() as td:
        project = make_project_in(td, "my-app", ALL_MINIMAL)
        # 第一次输入非法名称被要求重试，第二次成功
        create.add_skill_flow(project, input_fn=make_input(["My Skill", "ok-name"]))
        fm = parse_frontmatter(project / "skills/ok-name/SKILL.md")
        assert fm["name"] == "ok-name" and fm["description"] == ""
        assert (project / "skills/ok-name/scripts").is_dir()


def test_add_skill_existing_rejected():
    with tempfile.TemporaryDirectory() as td:
        project = make_project_in(td, "my-app", ALL_MINIMAL)
        create.add_skill_flow(project, input_fn=make_input(["dup-skill"]))
        expect_exit(create.add_skill_flow, project, input_fn=make_input(["dup-skill"]))


def test_add_skill_missing_project_rejected():
    """add-skill 作用于非 AAP 项目（缺 app.yaml）应被 CLI 层校验拒绝。"""
    with tempfile.TemporaryDirectory() as td:
        expect_exit(create.require_project, Path(td) / "not-aap")


# ---------- add-subagent ----------

def test_add_subagent_flow_creates_dir_and_md():
    with tempfile.TemporaryDirectory() as td:
        project = make_project_in(td, "my-app", ALL_MINIMAL)  # 未创建 subagents/
        # 依次回答：确认创建 subagents/ 目录、输入名称
        create.add_subagent_flow(project, input_fn=make_input(["", "code-reviewer"]))
        md = project / "subagents/code-reviewer.md"
        assert md.is_file()
        fm = parse_frontmatter(md)
        assert fm["name"] == "code-reviewer" and fm["description"] == ""


def test_add_subagent_existing_rejected():
    with tempfile.TemporaryDirectory() as td:
        project = make_project_in(td, "my-app", ALL_MINIMAL)
        create.add_subagent_flow(project, input_fn=make_input(["", "reviewer"]))
        # 目录已存在，无需再确认；同名 .md 已存在 → 拒绝
        expect_exit(create.add_subagent_flow, project,
                    input_fn=make_input(["reviewer"]))


def test_add_subagent_decline_dir_cancels():
    with tempfile.TemporaryDirectory() as td:
        project = make_project_in(td, "my-app", ALL_MINIMAL)
        expect_exit(create.add_subagent_flow, project, input_fn=make_input(["n"]))


def test_add_subagent_empty_name_cancels():
    with tempfile.TemporaryDirectory() as td:
        project = make_project_in(td, "my-app", ALL_MINIMAL)
        # 确认创建目录后输入空名称 → 取消，不产生任何 .md
        create.add_subagent_flow(project, input_fn=make_input(["y", ""]))
        assert not any(project.glob("subagents/*.md"))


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
