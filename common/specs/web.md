# About服务端

服务端使用nginx，路径划分：

```
/
    index.html               # 主入口
    reports/                 # 报告模块（对应磁盘 /var/www/html/reports/）
        index.html               # 报告模块入口
        AIR_yyyy-mm-dd.md        # 报告文件（publish-report.sh 发布）
        list/                    # [虚拟路由] nginx autoindex JSON 目录列表，非磁盘目录
```

总体工作流参考：

```
Agent任务生成报告（Markdown格式），放到 /var/www/html/reports  --> nginx自动索引为json文件列表（autoindex_format json）
用户访问 /reports/ 路径 --> index.html js解析访问json文件列表，用marked.js渲染Markdown文档
```

Nginx配置参考：

```
    location /reports/ {
        alias /var/www/html/reports/;
        index index.html;

        types {
            text/markdown md;
            text/html html;
            text/css css;
            application/javascript js;
        }
        charset utf-8;
        add_header X-Content-Type-Options nosniff;
    }

    location = /reports/list {
        return 301 /reports/list/;
    }

    location ^~ /reports/list/ {
        alias /var/www/html/reports/;
        index __no_index__;
        autoindex on;
        autoindex_format json;
        autoindex_exact_size off;
        add_header Cache-Control "no-store";
        add_header X-Content-Type-Options nosniff;
    }
```

# /index.html 设计

**要求**：

1. 页面居中设计，使用屏幕中间三分之一显示内容
2. 放入 reports 链接，标题为“AI调研报告”


# /reports/index.html 设计

/reports/index.html 要做的事情：

1. 遍历 /reports/list/ 目录列表JSON并展示
2. 调用marked.js进行Markdown文件渲染

参考代码如下：（下面仅为**参考代码**）

```html
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Reports</title>
  <link rel="stylesheet" href="./github-markdown.min.css" />
  <style>
    body { max-width: 920px; margin: 24px auto; padding: 0 16px; }
    #list a { display: block; padding: 6px 0; }
  </style>
</head>
<body class="markdown-body">
  <div id="list"></div>
  <article id="doc"></article>
  <script src="./marked.min.js"></script>
  <script>
    const params = new URLSearchParams(location.search);
    const file = params.get('f');
    if (file && !file.includes('..') && file.endsWith('.md')) {
      fetch('./' + encodeURIComponent(file))
        .then(r => r.ok ? r.text() : Promise.reject(r.status))
        .then(md => {
          document.title = file;
          document.getElementById('list').innerHTML = '<a href="./">← 返回列表</a><hr>';
          document.getElementById('doc').innerHTML = marked.parse(md);
        });
    } else {
      fetch('./list/')
        .then(r => r.json())
        .then(items => {
          document.getElementById('list').innerHTML =
            '<h2>报告列表</h2>' +
            items.map(n => `<a href="?f=${encodeURIComponent(n)}">${n}</a>`).join('');
        });
    }
  </script>
</body>
</html>
```

**要求**：

1. 需要按时间排序，最新的报告放到最前面
2. 页面居中设计，使用屏幕中间三分之一显示内容
3. 详情视图支持目录导航：右上角悬浮「目录」按钮展开章节列表（h1~h3，GitHub 风格 slug 锚点），
   点击条目平滑滚动到对应章节；无标题文档隐藏入口；亮/暗色主题适配

# 本地调试（mock_server.py）

调 report_index.html 样式时无需真实 nginx，用 mock_server.py 在本地模拟同样的路由行为：

```bash
cd common
uv run mock_server.py     # 打开 http://127.0.0.1:8010/reports/
```

- mock 数据目录为 `mock_reports/`（含示例报告），增删 `AIR_yyyy-mm-dd.md` 即可改变报告列表
- 编辑 report_index.html 或 mock_reports/ 下文件保存后，浏览器自动刷新（SSE livereload，`--no-livereload` 可关闭）
- github-markdown.min.css、marked.min.js 启动时后台从 CDN 预取缓存到 `mock_reports/.assets/`（已 gitignore）；离线时 404，由页面自身 CDN 回退兜底
- 路由与 nginx 行为 1:1 对应（autoindex JSON、无斜杠 301 等），与真实 nginx 的差异见 mock_server.py 文件头注释
- 测试：`uv run --script test_mock_server.py`

