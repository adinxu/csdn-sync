# csdn-sync

把 CSDN 博客单向同步到本地 Jekyll 仓库的归档工具。

- 只做 CSDN → 本地 单向同步，不回写。
- 支持 Markdown 原文（`markdowncontent`）与富文本 HTML→Markdown（有损转换 + 保留 HTML 快照）。
- 图片本地化到 `assets/posts/<csdn_id>/`，按内容 hash 命名去重。
- 私密文章写到仓库外的 `private_dir`，不进入公开仓库。
- 以 `csdn_id` 为权威主键 + 内容 hash 做增量同步，重复运行幂等。
- HTTP 层使用 `curl` 子进程（Python requests 会触发 CSDN WAF 521）。

## 依赖

- Python 3.10+
- `PyYAML`
- 系统 `curl`

## 配置

复制 `config.example.yaml` 为 `config.yaml` 并按本机情况修改（`config.yaml` 已加入 `.gitignore`，不会提交）：

```yaml
username: your_csdn_username
cookie_file: ~/.csdn_cookie
site_dir: ~/path/to/your-jekyll-site
posts_dir: _posts
assets_dir: assets/posts
private_dir: ~/csdn-private-archive
state_dir: .csdn-sync
download_images: true
include_private: true
include_drafts: false
request_delay: 1.2
max_retries: 3
timeout: 30
replace_existing: true
```

Cookie 获取：浏览器登录 CSDN 后，开发者工具复制 `blog.csdn.net` 请求头里的 `Cookie`，
保存到 `cookie_file`（建议 `chmod 600`）。Cookie 过期时 `login` / `pull` 会报错，需重新粘贴。

## 使用

```bash
cd csdn-sync

python3 -m csdn_sync init             # 生成默认配置与目录（如已有配置用 --force 覆盖）
python3 -m csdn_sync login            # 校验 Cookie 登录态
python3 -m csdn_sync list             # 列出文章（可加 --json）
python3 -m csdn_sync pull --all       # 全量增量同步（已同步且无变更的跳过）
python3 -m csdn_sync pull --id 123456 # 同步指定文章（可多次 --id）
python3 -m csdn_sync pull --all --dry-run  # 只预览不写入
python3 -m csdn_sync pull --all --force    # 忽略 hash 强制重写
python3 -m csdn_sync verify           # 校验本地文件与索引
python3 -m csdn_sync report           # 查看最近同步报告
```

## 目录结构

```
<site_dir>/
├── _posts/YYYY-MM-DD-标题.md
├── assets/posts/<csdn_id>/<hash>.<ext>
├── .gitignore                 # 自动加入 .csdn-sync/
└── .csdn-sync/                # 不同步到 git
    ├── index.json             # articleId -> 文件/状态/hash
    ├── raw/<id>.html          # 富文本原始 HTML 快照
    ├── backup/                # 覆盖前备份（含 pre-replace/）
    └── reports/               # 同步报告 JSON

<private_dir>/
├── _posts/YYYY-MM-DD-标题.md
└── assets/posts/<csdn_id>/<hash>.<ext>
```

## 同步逻辑

- 远端 hash（规范化后的原文内容）与 `index.json` 中记录一致且本地文件存在 → 跳过。
- 远端变更 → 备份旧文件后覆盖；若检测到本地被手改，也会先备份再覆盖并在报告中提示。
- 远端文章消失 → 仅在报告中列出 `missing`，不删除本地文件。
- 首次全量同步（`replace_existing: true` 且未初始化）→ 把 `_posts/` 下未跟踪的现有 md 移到 `.csdn-sync/backup/pre-replace/` 后由新内容覆盖。

## 已知限制

- 富文本转换有损（表格/复杂样式可能简化）；原始 HTML 保留在 `.csdn-sync/raw/`。
- 依赖 CSDN 内部接口与签名（appKey 等），接口变更时需更新 `csdn_sync/http.py`。
- 图片下载依赖 `Referer`；极少数已被 CSDN 删除的图会拿到占位图。
- Jekyll 无法在本地构建验证（本机无 Ruby），已做文件名/frontmatter/Liquid/图片路径校验。
