## About AITASK

`Agent应用项目`(Agent Application Project, AAP)，是为了完成某种业务的包含工具、skill、subagent、prompt的项目，项目在部署到某个Agent后进入运行态完成业务需求。

本代码仓库用于管理`Agent应用项目`，AAP项目经过dep.py部署后，才可以在Agent中运行。

## 目录结构

本仓库下每个子目录为一个`Agent应用项目`。

```
common/          # 公共的脚本、资源、文档
	specs/           # 需求&设计文档
	dep.py           # 部署脚本
	create.py        # 创建AAP脚本
	......
agent-app1/      # Agent应用项目1
agent-app2/      # Agent应用项目2
```


`Agent应用项目` 目录结构如下：

```
/
	scripts/      # 保存脚本的目录（脚本目录可包含脚本配置文件）
	tools/        # 保存MCP工具的目录
	skills/       # 保存skills的目录
	subagents/    # 保存子agent的目录
	prompts/      # 保存AGENTS.md、示例prompt的目录
	plugins/      # 保存插件的目录
	doc/          # 保存文档（需求文档、使用手册、文本知识库）的目录
		specs/    # 保存需求文档的目录
	attachments/  # 保存附件的目录
	specs.md      # 需求文档（doc/specs和specs.md二选一）
	app.yaml      # 元信息
```

## 注意事项

1. 脚本建议使用python（不强约束），使用内联脚本元数据定义三方依赖，使用uv run --script执行，如果没有必要不要使用模块化方式分文件实现。
2. 工具编写后要进行测试，测试脚本以 `test_` 开头。
3. 脚本和工具注意加注释。
4. 文件名有限使用下划线命名，脚本、工具代码命名遵循对应编程语言的编程规范。

