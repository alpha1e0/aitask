# About服务端

服务端使用nginx，路径划分：

```
/
    index.html         # 主入口
    report/            # 报告模块
        index.html         # 报告模块入口
        AIR_yyyy-mm-dd.md  # 报告文件
```

总体工作流参考：

```
Agent任务生成报告（Markdown格式），放到 /var/www/html/reports  --> nginx自动索引report.json（autoindex_format json）
用户访问 /reports/ 路径 --> index.html 解析nginx遍历report.json，用marked.js渲染
```

Nginx配置参考：

```
location /reports/ {
    alias /var/www/reports/;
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

location = /reports/list.json {
    alias /var/www/reports/;
    autoindex on;
    autoindex_format json;
    autoindex_exact_size off;
}

```

# /index.html 设计

**要求**：

1. 页面居中设计，使用屏幕中间三分之一显示内容
2. 放入 report链接，标题为“调研报告”


# /reports/index.html 设计

/reports/index.html 要做的事情：

1. 遍历report.json并展示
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
      fetch('./list.json')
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

