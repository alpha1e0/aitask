# 1 关于Agent应用项目

`Agent应用项目`(Agent Application Project, AAP)，是为了完成某种业务的包含工具、skill、subagent、prompt的项目，项目在部署到某个Agent后进入运行态完成业务需求。

`Agent应用项目` 目录结构如下：

```
/
	scripts/      # 保存脚本的目录（脚本目录可包含脚本配置文件）
	tools/        # 保存MCP工具的目录
	skills/       # 保存skills的目录
	subagents/    # 保存子agent的目录
	prompts/      # 保存AGENTS.md、示例prompt的目录
		AAP.md        # 保存AGENTS.md、CLAUDE.md（在部署的时候需要改名为AGENTS.md、CLAUDE.md）
	plugins/      # 保存插件的目录
	doc/          # 保存文档（需求文档、使用手册、文本知识库）的目录
		specs/    # 保存需求文档的目录
	attachments/  # 保存附件的目录
	specs.md      # 需求文档（doc/specs和specs.md二选一）
	app.yaml      # 元信息
```

AAP项目中，agents文件映射：

```
源文件                Claude Code           DSH
prompts/AAP.md    → CLAUDE.md(放根)      AGENTS.md(改名放根)
prompts/AGENTS.md → CLAUDE.md(改名放根)  AGENTS.md(放根)
prompts/CLAUDE.md → CLAUDE.md(放根)      AGENTS.md(改名放根)
```

*为了避免agents文件在开发态被识别并加载，一般建议用AAP.md*

# 2 部署模块

## 2.1 app.yaml

每个`Agent应用项目`都有 app.yaml 文件，它定义了agent应用醒目的元信息：

- 名称
- 版本
- 描述
- 部署信息

```
name: AI行业日报
version: 0.0.1
description: 获取每日AI行业信息总结为简报
dep:
	include: []       # 包含哪些文件、目录，匹配规则和.gitignore保持一致
	excluede: []      # 排除哪些文件、目录，匹配规则和.gitignore保持一致
```

## 2.2 dep.py

dep.py用于根据app.yaml将`Agent应用项目`部署到指定的Agent工作目录。

dep.py cli接口：

```
dep.py <项目目录> -t dsh -f <目标路径>
```

**参数：**

- "-t"，部署类型，支持deepseek-harness、claude code等智能体
- "-f"，部署位置，路径名，可相对路径，会自动创建对应工作目录

**示例：**

```
uv run --script dep.py ai-research -t dsh -f "/home/tom/ai-research"
```

### 2.2.1 deepseek harness（dsh）部署

dsh的目录结构：

```
my-dsh-workspace/                     # 工作区根目录（建议执行 git init，dsh 会以此作为 projectRoot）
├── AGENTS.md                         # [自动加载] 项目级全局指令/规范（dsh-agent-instructions 自动发现）
├── .env                              # [自动加载] 项目级环境变量（如 API Key、自定义端口，优先级高于 ~/.dsh/.env）
├── cordis.patch.yml                  # [手动引用/挂载] 声明本地插件、MCP Server、Subagent 预设的装配配置
│
├── .dsh/                             # DeepSeek Harness 项目级原生约定目录（优先级最高，Rank 100）
│   └── skills/                       # [自动发现] 项目级 Skill 目录（kebab-case 命名）
│       ├── code-review/              # 形态一：目录包（推荐，可附带辅助脚本和模板）
│       │   ├── SKILL.md              # 必填：含 name/description frontmatter 与执行步骤
│       │   ├── scripts/              # 可选：供 Skill 指令调用的本地脚本
│       │   └── templates/            # 可选：输出模板
│       └── quick-summary.md          # 形态二：扁平单文件 Skill
│
├── .agents/                          # [自动发现] 跨 Agent 通用规范目录（Rank 200，与 Claude Code/Codex 兼容）
│   ├── skills/                       # 若希望 Skill 同时被其他 Agent 工具复用，可放此处
│   └── notes/                        # 可选：存放架构决策或背景说明（Agent Notes）
│
├── plugins/                          # 本地自研的 Cordis 插件源码（工具 & Subagent 必须走插件机制）
│   ├── dsh-tool-custom/              # 自定义工具插件（通过 ctx.tools.register 注册）
│   │   ├── package.json              # 包含 dsh 插件声明与依赖
│   │   └── src/
│   │       └── index.ts              # 使用 defineTool 定义 schema 与执行逻辑
│   └── dsh-subagent-custom/          # 自定义 Subagent 提供方（注册到 ctx.subagents）或工作流编排
│       ├── package.json
│       └── src/
│           └── index.ts
│
└── mcp-servers/                      # 可选：通过标准 MCP 协议挂载的本地轻量工具（无需写 Cordis 插件）
    └── local-db-tool/
        └── server.py
```

### 2.2.2 claude code 部署

claude code的目录结构：

```
my-claude-workspace/                  # 工作区根目录（建议执行 git init，作为项目根）
├── CLAUDE.md                         # [自动加载] 项目级全局上下文、编码规范与路由规则
├── .mcp.json                         # [自动加载] 项目级工具配置（挂载本地或远程 MCP Server）
│
├── .claude/                          # Claude Code 原生项目级约定目录
│   ├── settings.json                 # [自动加载] 团队共享权限规则、环境变量与 Hooks 配置
│   ├── settings.local.json           # [自动加载/建议gitignore] 个人本地覆盖配置与私有密钥
│   │
│   ├── skills/                       # [自动发现] 项目级 Skill 目录
│   │   └── code-review/              # 必须为目录形式，名称建议 kebab-case
│   │       ├── SKILL.md              # 必填：含 name/description frontmatter 与指令步骤
│   │       ├── scripts/              # 可选：供 Skill 执行的辅助脚本
│   │       └── templates/            # 可选：输出模板或参考文档
│   │
│   └── agents/                       # [自动发现] 项目级 Subagent 定义目录
│       └── security-auditor.md       # 每个 .md 文件即为一个独立 Subagent（含 tools/model 权限限制）
│
└── tools/                            # 存放自研工具源码，通过 .mcp.json 或 Skill 脚本调用
    └── custom-mcp-server/            # 自定义工具（以 MCP Server 暴露给 Claude Code）
        ├── pyproject.toml            # 或 package.json
        └── server.py                 # 使用 FastMCP / MCP SDK 编写的具体工具函数
```

# 3 创建模块

create.py 是交互式的CLI脚本，用于创建AAP项目、为指定项目创建skill、subagent。

cli接口：

```
create.py create|add-skill|add-subagent <项目名称>
```

创建目录结构：
- app.yaml，默认创建
- prompts/AAP.md，默认创建
- scripts，提示用户，确认后创建
- skills，提示用户，确认后创建，提示用户增加第一个skill，进入添加skill流程
- subagents，提示用户，确认后创建
- plugins，提示用户，确认后创建
- doc，提示用户，确认后创建
- attachments，提示用户，确认后创建
- spces，提示用户，用户选择单文件还是文件夹，然后创建

添加skill流程：提示用户输入skill名称，确认后创建skill目录、SKILL.md（注意yaml frontmatter）、scripts目录
