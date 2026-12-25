---
name: publish-report
description: 发布Markdown格式报告到本机网站
---

使用命令行工具 `publish-report` 完成报告发布，使用方法：

```
sudo -n publish-report <SOURCE> [TARGET-NAME]
```

- SOURCE: 必选参数，报告文件的路径
- TARGET-NAME: 可选参数，新的报告文件名

例如：

```
sudo -n publish-report /home/ubuntu/ai_research/output/2026-12-24.md
sudo -n publish-report ~/ai_research/output/2026-12-24.md AIR_2026-12-24.md
```

**注意**，必须使用sudo提权

部署后，可通过 `curl -I https://ai0110.cc/reports/<REPORT_NAME>`  来确认是否部署成功。