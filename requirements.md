# CSDN 博客 → Jekyll 本地归档工具 — 需求定稿（v3，已确认全部决策）

> 源：https://blog.csdn.net/<username>
> 目标：https://github.com/<username>/<username>.github.io（Jekyll / so-simple 主题）
> 同步方向：**CSDN → 本地 单向**（不回写）
> 触发：手动命令行触发

---

## 1. 已确认决策

| # | 决策 |
|---|---|
| 1 | 单向同步（CSDN → 本地），不做回写 |
| 2 | 富文本老文章接受有损 HTML→MD 转换 |
| 3 | 图片本地化下载到 `assets/posts/<csdn_id>/`，md 内改为 `/assets/posts/<csdn_id>/<file>` |
| 4 | 扁平目录；文件名按标题，加时间前缀便于排序 |
| 4a | 现有 78 篇**直接删除**，由新拉取内容覆盖（原内容本就来自 CSDN） |
| 5 | 不含草稿；含公开、私密、专栏。**私密文章不公开**：不进入公开仓库/`_posts/`，单独存本地私有目录 |
| 6 | 技术栈按实现需要选（建议 Python 3 CLI） |
| 7 | 归档目标为 Jekyll 仓库 `<username>/<username>.github.io`；`.csdn-sync/` 加入 `.gitignore` |
| 8 | 手动触发，不做定时任务 |
| 9 | 接受复用浏览器登录态，方式：**手动导出/粘贴 Cookie** |
| 10 | 主要运行环境 macOS / Linux |

---

## 2. 目标仓库实测（已克隆确认）

- Jekyll + `remote_theme: mmistakes/so-simple-theme`，`markdown: kramdown`，`mathjax.enable: true`。
- `liquid.error_mode: strict`（模板语法错误会导致构建失败）。
- `permalink: /:categories/:title/`。
- 文章位于 `_posts/`，命名 `YYYY-MM-DD-标题.md`（中文文件名已有先例）。
- 现有 front-matter 仅：`title`、`categories`（列表）、`tags`（列表）。**没有任何 `csdn_id` 字段**。
- 当前已有 **78 篇**文章，日期止于 `2022-03-28`，正文中的图片大量是外链（`img-blog.csdn.net`、`img-blog.csdnimg.cn` 等），并非本地化。
- 站点已使用 `assets/` 目录（含 `assets/audio/`）、`images/` 目录。

### 2.1 必须适配的 Jekyll 约束（重要）

1. **`.assets` 这类点号开头目录不会被 Jekyll 发布**：Jekyll 默认忽略 `.` 和 `_` 开头的文件/目录，不会复制到 `_site`。因此图片**不能**放 `.assets/`，需放到可被服务的普通路径，建议：
   - `assets/posts/<csdn_id>/<hash>.<ext>` 或 `images/posts/<csdn_id>/...`
   - md 中用 `![](/assets/posts/<id>/<file>)`（绝对路径最稳，兼容 permalink 变化）。
2. **文件名日期前缀是 Jekyll 硬要求**：`_posts/` 下必须是 `YYYY-MM-DD-slug.md`。所以"时间前缀"= CSDN 原文发布日期。同日同标题冲突时追加 `-<csdn_id>` 或 `-2`。
3. **Liquid strict 模式**：正文若含 `{{ }}`、`{% %}`（代码示例/模板语法）会破坏构建。写入时需检测并用 `{% raw %}...{% endraw %}` 包裹相关代码块/片段。
4. **kramdown 差异**：HTML 标签、表格、公式（MathJax 已启用）按 kramdown 规则输出；转换时尽量输出标准 Markdown，避免依赖 GFM 特有语法。
5. **`categories` 参与 URL**（`/:categories/:title/`）：分类需清洗（去空格/非法字符），避免空分类导致 URL 异常。
6. **现有 78 篇**：无 `csdn_id`，已确认直接删除并由新拉取结果覆盖（删除前备份）。

---

## 3. 数据模型与本地 ↔ CSDN 映射

### 3.1 主键
- 权威主键：**CSDN `articleId`**（URL `.../article/details/{id}` 中，永久不变）。
- 写入每个 md 的 front-matter `csdn_id`；文件名/标题变化不影响映射。

### 3.2 目录结构（目标仓库内）

```
<site>/
├── _posts/
│   └── YYYY-MM-DD-标题.md              # 扁平；含 csdn_id
├── assets/posts/<csdn_id>/<hash>.<ext> # 本地化图片（可被 Jekyll 服务）
└── .csdn-sync/                         # 工具状态（点号目录，Jekyll 忽略；并加入 .gitignore）
    ├── index.json                      # articleId → 文件路径 / 状态
    ├── state/<id>.json                 # 每篇同步基线 hash、时间、converter 版本
    ├── backup/                         # 覆盖前备份（含 pre-replace/）
    ├── raw/                            # 富文本原始 HTML 快照
    └── reports/                        # 同步报告

<project>/private-archive/                 # 私密文章（仓库外，不公开）
└── _posts/ + assets/posts/<csdn_id>/   # 同结构，独立目录
```

### 3.3 front-matter 映射（CSDN → Jekyll）

```yaml
---
title: 文章标题
date: 2021-03-15 10:20:30 +0800     # CSDN 首次发布时间（决定文件名前缀与排序）
categories: [专栏名]                 # 清洗后的分类；无则给默认值
tags: [tag1, tag2]
csdn_id: 12345678
csdn_url: https://blog.csdn.net/<username>/article/details/12345678
csdn_updated: 2022-01-01 09:00:00 +0800
csdn_type: original                  # original / reprint / translate
csdn_visibility: public              # public / private
source_format: markdown              # markdown / richtext
---
```

> `layout: post`、`comments`、`share` 已由 `_config.yml` 的 defaults 统一提供，无需每篇写。
> `csdn_*` 字段用于映射与同步判定；不影响 so-simple 主题展示。

### 3.4 同步状态与变更检测

- `remote_hash`：规范化后的远端原文内容 sha256（剥离 CSDN 尾部版权/推广、统一换行与首尾空白）。
- `local_hash`：上次写入本地的正文 hash。
- `last_synced_at`、`converter_version`（富文本转换器升级后可选择性重转）。
- 因只做单向，逻辑简化：
  - 远端 hash 未变 → 跳过；
  - 远端 hash 变了 → 更新本地正文（并保留旧版到 `.csdn-sync/backup/<id>/` 或依赖 git 历史）；
  - 本地被手工改过（local_hash 与当前文件不符）→ 默认**仍以远端为准**覆盖，但在报告中提示"本地有手改，已备份"（可配 `--keep-local` 跳过）。
  - 远端文章消失/转私密 → 标记 `remote_missing`，**不自动删除**本地文件，仅报告。

---

## 4. 功能需求（定稿）

### F1 认证（P0）
- 复用浏览器登录态：支持从浏览器 Cookie 导入或手动粘贴 Cookie（至少含 `UserID`、`UserToken`）。
- 启动时校验登录态；失效则明确报错并提示重登。
- 不保存账号密码；Cookie 仅存本地且文件权限收紧（0600）。
- 实测：普通 HTTP 请求会被 CSDN WAF 拦截（安全验证页），因此必须带真实浏览器会话头（Cookie + 合理 UA）。

### F2 文章清单（P0）
- 分页拉取作者全部文章（公开 + 私密 + 专栏，**排除草稿**）。
- 字段：ID、URL、标题、发布/更新时间、标签、专栏/分类、类型、可见性。
- 输出清单快照，用于对比新增/变更/消失。

### F3 原文获取（P0）
- Markdown 文章：走 Markdown 编辑器数据接口取原始 md。
- 富文本文章：取 HTML → 转换 MD（有损可接受），保留原始 HTML 快照于 `.csdn-sync/raw/<id>.html`。
- 清洗 CSDN 自动附加的版权声明/推广尾部，规范化空白后计算 hash。
- 不抓详情页渲染结果作为主来源。

### F4 本地写入（P0）
- 输出 Jekyll 兼容 md：`_posts/YYYY-MM-DD-标题.md`。
- 标题/分类/标签/日期/ID 写入 front-matter（见 3.3）。
- 文件名清洗：去除 `/ \ : * ? " < > |` 等非法字符，限制长度；同日同名冲突追加 `-<csdn_id>`。
- 检测 Liquid 语法并做 `{% raw %}` 保护。
- 图片：下载到 `assets/posts/<csdn_id>/`（带 `Referer: https://blog.csdn.net/`），按内容 hash 命名去重，正文链接改写为 `/assets/posts/<csdn_id>/<file>`。
- 编码 UTF-8，统一换行。

### F5 增量同步（P0）
- 仅处理新增/远端有变更的文章。
- 幂等：重复运行不重复改写。
- `--dry-run` 预览动作；`--id N` 单篇；`--all` 全量。
- 失败重试（指数退避）+ 请求限速/随机延迟，规避风控。
- 单篇失败不中断整体，可续跑。
- 同步报告（文本 + JSON）：新增/更新/跳过/失败/消失 明细。

### F6 现有文章处理（P0，已确认）
- 首次同步前**删除 `_posts/` 下现有 78 篇**（内容本就来自 CSDN），由新拉取结果全量覆盖。
- 删除前将旧文件备份到 `.csdn-sync/backup/pre-replace/`（防误删；也可依赖 git 历史）。
- 之后 `_posts/` 只由本工具维护。

### F7 私密文章处理（P0，已确认）
- 公开仓库为 public，私密文章**不得进入 `_posts/` 或任何会提交到 GitHub 的路径**。
- 私密文章输出到独立本地目录（如 `<project>/private-archive/`，在仓库之外），同样写 front-matter 与本地化图片。
- 配置项 `private_output_dir`；该目录不纳入 git、不随仓库推送。

### F8 CLI（P1）
建议 Python 3 + Typer/Click：
- `csdn-sync init`：初始化配置与 `.csdn-sync/`
- `csdn-sync login`：导入/校验 Cookie
- `csdn-sync list`：拉取并展示文章清单
- `csdn-sync pull [--id N] [--all] [--dry-run]`：拉取/增量同步
- `csdn-sync verify`：校验索引与本地一致性
- `csdn-sync report`：查看最近同步报告

依赖建议：`httpx`/`requests`、`PyYAML`、`python-frontmatter`、`markdownify` 或 `html2text`（富文本转换）、`rich`（可选）、`browser-cookie3`（可选，导入浏览器 Cookie）。

---

## 5. 非功能需求

- 安全：不存密码；Cookie 0600；`.csdn-sync/` 加入 `.gitignore`；私密文章只存仓库外私有目录。
- 健壮：接口变更/网络异常不崩溃，单篇失败可续跑。
- 可维护：抓取 / 解析 / 转换 / 写入 / 同步分层；CSDN 接口适配层独立。
- 可移植：macOS / Linux。
- 可追溯：归档目录本身用 git 管理版本。

---

## 6. 实施计划

| 阶段 | 内容 | 验收 |
|---|---|---|
| M0 技术验证 | 用你的 Cookie 实测文章清单接口、Markdown 编辑器原文接口、富文本 HTML 接口、图片下载（带 Referer） | 能稳定拿到 1 篇 md 原文 + 1 篇富文本 HTML + 1 张图 |
| M1 最小可用 | 认证 + 清单 + Markdown 文章拉取 + 写入 `_posts/` + front-matter | 拉取若干篇 Jekyll 可直接构建 |
| M2 完整归档 | 富文本转 MD + HTML 快照 + 图片本地化 + Liquid 保护 + 文件名清洗 | 全量文章含图可离线浏览 |
| M3 增量同步 | hash 检测 + 状态/备份 + 报告 + 重试限速 + 现有文章合并 | 重复运行幂等、变更可检测 |
| M4 收尾 | verify 命令、文档、边界处理（私密/专栏/消失文章） | 可长期手动维护 |

---

## 7. 已确认项（原待确认问题）

1. 现有 78 篇：直接删除，由新拉取覆盖（删除前备份）。
2. 图片目录：`assets/posts/<csdn_id>/`。
3. 私密文章：不公开，单独存本地私有目录，不进公开仓库。
4. `.csdn-sync/` 加入 `.gitignore`。
5. Cookie：手动导出/粘贴。

---

## 8. M0 技术验证结果（已完成）

用真实 Cookie 实测通过：

| 能力 | 接口 | 说明 |
|---|---|---|
| 文章清单（含私密/排除草稿） | `GET https://web-api.csdn.net/blog/phoenix/console/v1/article/list?page=&pageSize=20&status=all_v2` | 需 `X-Ca-*` 签名（appKey `171297562`，含 `X-Ca-Timestamp`）。返回 `count` 与列表；`status=all_v2` = 已发布含私密，不含草稿 |
| 原文/HTML 获取 | `GET https://bizapi.csdn.net/blog-console-api/v3/editor/getArticle?id=<id>` | 需 `X-Ca-*` 签名（appKey `203803574`）。`editor_type=1` → `markdowncontent` 为原始 md；`editor_type=0` → `content` 为 HTML |
| 图片下载 | 图片 CDN（`i-blog.csdnimg.cn` / `img-blog.csdn.net` 等） | 需带 `Referer`；老图无扩展名时按 `Content-Type` 判扩展名；注意 `application/x-bmp` |
| 客户端 | `curl` 子进程 | Python `requests` 会触发 WAF 521，curl 正常；因此 HTTP 层统一走 curl |

实测数据：**已发布 155 篇**（公开 135 + 私密 20，草稿 9 已排除）；其中 **Markdown 140 篇、富文本 15 篇**；正文图片全部本地化。

## 9. 实现状态

- 工具：`<project>/csdn-sync/`（Python 3 CLI，见该目录 README）
- 配置：`<project>/csdn-sync/config.yaml`
- Cookie：`<project>/csdn-sync/.csdn/cookie.txt`（0600）
- 目标仓库本地克隆：`<project>/adinxu.github.io`
- 已执行全量同步：`_posts` 135 篇（公开）、`assets/posts` 234 个图片（约 75MB）；私密 20 篇在 `<project>/private-archive`（仓库外）；现有 78 篇已备份到 `.csdn-sync/backup/pre-replace/`；`.csdn-sync/` 已加入 `.gitignore`。
- 待你确认后再 `git commit / push` 到 GitHub（未自动提交）。

### 后续使用

```bash
cd csdn-sync
python3 -m csdn_sync login            # 校验 Cookie
python3 -m csdn_sync list             # 查看文章清单
python3 -m csdn_sync pull --all       # 增量同步（已同步的自动跳过）
python3 -m csdn_sync pull --id <id>   # 同步单篇
python3 -m csdn_sync pull --all --dry-run  # 预览
python3 -m csdn_sync verify           # 校验本地文件与索引
```
