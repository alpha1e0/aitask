/**
 * test_web_index.mjs — 服务端入口页测试
 *
 * 不依赖浏览器：从 report_index.html 中提取内联主脚本，在 Node 里以 mock 的
 * document/window/fetch 环境运行，验证：
 *   1. 报告列表按时间倒序（最新在前）
 *   2. 非 .md 文件（index.html、marked.min.js、目录）被过滤
 *   3. 文件名 HTML 转义，防注入
 *   4. ?f= 详情分支：marked 渲染、返回链接、标题更新
 *   5. 路径穿越（..）被拒绝，回退到列表视图
 *   6. root_index.html 含“调研报告”链接指向 ./report/
 *   7. 目录导航：标题 slug 生成（中文保留/去标点/重名去重）、面板 HTML 转义与层级标注
 *   8. 目录导航：无标题文档隐藏入口；带 hash 打开时滚动到对应章节
 *
 * 运行：node test_web_index.mjs
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

let failed = 0;
function assert(cond, msg) {
  if (cond) {
    console.log('PASS:', msg);
  } else {
    console.error('FAIL:', msg);
    failed++;
  }
}

/* ---------- 提取 report_index.html 的内联主脚本（第 2 个内联 <script>） ---------- */
const html = readFileSync(fileURLToPath(new URL('./report_index.html', import.meta.url)), 'utf-8');
const scripts = [...html.matchAll(/<script(?![^>]*src)[^>]*>([\s\S]*?)<\/script>/g)];
assert(scripts.length >= 2, 'report_index.html 包含两个内联脚本');
const mainJs = scripts[scripts.length - 1][1];

/* ---------- mock 浏览器环境 ---------- */
// 元素缓存：id -> { innerHTML, textContent, hidden, ... }
// textContent/innerHTML 用访问器模拟浏览器行为：二者互为子节点内容的两种视图，
// 任一赋值都会替换全部子节点，因此另一个随之清空
const elements = {};
function el(id) {
  return (elements[id] ||= {
    id, hidden: true, title: undefined, _text: '', _html: '',
    insertAdjacentHTML(_pos, s) { this._html += s; },
    addEventListener() {},                 // 目录导航的事件监听：测试场景不触发回调
    setAttribute() {},                     // aria-expanded 等属性写入
    contains() { return true; },           // hash 目标包含检查：mock 恒真
    querySelectorAll() { return []; },     // 默认文档无标题；目录场景按需覆写返回夹具
    scrollIntoView() { this._scrollCalled = true; },
    get textContent() { return this._text; },
    set textContent(v) { this._text = v; this._html = ''; },
    get innerHTML() { return this._html; },
    set innerHTML(v) { this._html = v; this._text = ''; },
  });
}
globalThis.document = { getElementById: el, addEventListener() {} };
globalThis.window = {
  marked: { parse: () => '<p>MOCKED_RENDER</p>' },  // mock marked.js 渲染结果
  scrollTo: () => {},
};

// mock nginx autoindex（/reports/list/）：JSON 格式（mtime 为 ISO UTC、size 为数字）
// 并混入应被过滤的 index.html、marked.min.js 和目录项
const files = {
  './list/': JSON.stringify([
    { mtime: '2026-12-20T03:25:36Z', size: 100,  name: 'AIR_2026-12-20.md', type: 'file' },
    { mtime: '2026-12-22T12:00:00Z', size: 200,  name: 'AIR_2026-12-22.md', type: 'file' },
    { mtime: '2026-12-19T03:25:36Z', size: 50,   name: 'AIR_2026-12-19<b>.md', type: 'file' }, // 文件名含 < 验证转义
    { mtime: '2026-12-21T00:00:00Z', size: 50,   name: 'marked.min.js', type: 'file' },
    { mtime: '2026-12-21T00:00:00Z', size: 300,  name: 'index.html', type: 'file' },
    { mtime: '2026-12-21T00:00:00Z', size: 4096, name: 'sub', type: 'directory' },
  ]),
  './AIR_2026-12-22.md': '# 报告标题\n\n正文内容',
};
globalThis.fetch = async (url) => {
  const key = url.startsWith('./') ? url : './' + url;
  if (key in files) {
    return {
      ok: true, status: 200,
      text: async () => files[key],
      json: async () => JSON.parse(files[key]),
    };
  }
  return { ok: false, status: 404 };
};

/* ---------- 场景 1：列表分支（默认无 ?f= 参数） ---------- */
globalThis.location = { search: '' };
new Function(mainJs)();                       // 执行页面主脚本入口
await new Promise(r => setTimeout(r, 20));    // 等待异步 fetch 完成

const listHtml = el('list').innerHTML;
assert(listHtml.includes('AIR_2026-12-22'), '列表展示最新报告 AIR_2026-12-22');
assert(
  listHtml.indexOf('AIR_2026-12-22') < listHtml.indexOf('AIR_2026-12-20') &&
  listHtml.indexOf('AIR_2026-12-20') < listHtml.indexOf('AIR_2026-12-19'),
  '报告按时间倒序排列（最新在前）'
);
assert(!listHtml.includes('marked.min.js') && !listHtml.includes('index.html'),
  '非 .md 文件被过滤');
assert(!listHtml.includes('sub</span>'), '目录项被过滤');
assert(listHtml.includes('&lt;b&gt;'), '文件名特殊字符被 HTML 转义');
assert(listHtml.includes('2026-12-22.md'), '详情链接带 ?f= 文件名参数');

/* ---------- 场景 2：详情分支（?f=AIR_2026-12-22.md） ---------- */
for (const k of Object.keys(elements)) delete elements[k];
globalThis.location = { search: '?f=AIR_2026-12-22.md' };
new Function(mainJs)();
await new Promise(r => setTimeout(r, 20));

assert(el('doc').innerHTML === '<p>MOCKED_RENDER</p>', '详情页经 marked.js 渲染');
assert(el('list').innerHTML.includes('返回列表'), '详情页提供返回列表链接');
assert(el('doc').hidden === false, '详情页可见');
assert(el('doc').textContent.includes('加载中') === false, '加载提示已清除');
assert(el('toc-btn').hidden === true, '无标题文档不显示目录入口');
assert(el('toc-panel').hidden === true, '无标题文档目录面板保持隐藏');

/* ---------- 场景 3：路径穿越防护（?f=../secret.md） ---------- */
for (const k of Object.keys(elements)) delete elements[k];
globalThis.location = { search: '?f=../secret.md' };
new Function(mainJs)();
await new Promise(r => setTimeout(r, 20));

assert(el('list').innerHTML.includes('调研报告'), '含 .. 的文件名回退到列表视图');
assert(el('doc').hidden === true, '含 .. 的文件名不进入详情视图');
assert(el('doc').innerHTML === '', '含 .. 的文件名未发起详情渲染');

/* ---------- 场景 4：root_index.html 静态检查 ---------- */
const root = readFileSync(fileURLToPath(new URL('./root_index.html', import.meta.url)), 'utf-8');
assert(root.includes('href="./reports/"'), 'root 入口包含指向 ./reports/ 的链接');
assert(root.includes('调研报告'), 'root 入口链接标题为“调研报告”');
assert(root.includes('width: 33.33%'), '页面内容使用屏幕中间三分之一宽度');

/* ---------- 场景 5：目录导航（详情渲染后构建 TOC + hash 定位） ---------- */
for (const k of Object.keys(elements)) delete elements[k];
// 标题夹具：覆盖 h1/h2/h3 层级、重名去重、中英混排标点、字面 HTML 文本转义
const tocHeads = [
  { tagName: 'H1', textContent: 'AI Agent 框架调研' },
  { tagName: 'H2', textContent: '概述' },
  { tagName: 'H2', textContent: '概述' },                // 重名 → slug 追加 -1
  { tagName: 'H2', textContent: '含<b>标记</b>的标题' },  // 面板 HTML 需转义
  { tagName: 'H2', textContent: '快速上手' },
  { tagName: 'H3', textContent: '安装 (Install)' },      // 标点去除 → 安装-install
];
const docEl5 = el('doc');
docEl5.querySelectorAll = () => tocHeads;  // mock DOM 不解析 HTML，直接返回标题夹具
globalThis.location = {
  search: '?f=AIR_2026-12-22.md',
  hash: '#%E6%A6%82%E8%BF%B0',             // “概述”的 percent-encoded 形态（浏览器实际存储值）
};
new Function(mainJs)();
await new Promise(r => setTimeout(r, 20));

const panelHtml = el('toc-panel').innerHTML;
assert(el('toc-btn').hidden === false, '有标题文档显示目录入口');
assert(el('toc-panel').hidden === true, '目录面板构建后默认收起');
assert(panelHtml.includes('href="#概述"') && panelHtml.includes('href="#快速上手"'),
  '目录条目指向章节锚点');
assert(tocHeads[0].id === 'ai-agent-框架调研', 'h1 slug：小写、空格转连字符、中文保留');
assert(tocHeads[1].id === '概述' && tocHeads[2].id === '概述-1', '重名标题 slug 追加 -1');
assert(tocHeads[5].id === '安装-install', 'slug 去除标点保留中英文');
assert(panelHtml.includes('&lt;b&gt;'), '目录文本经 HTML 转义');
assert(panelHtml.includes('class="lv1"') && panelHtml.includes('class="lv3"'),
  '目录条目标注层级（lv1/lv3）');
assert(el('概述')._scrollCalled === true, '带 hash 打开时滚动到对应章节');

console.log(failed ? `\n${failed} 项断言失败` : '\n全部断言通过');
process.exit(failed ? 1 : 0);
