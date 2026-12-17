"""Command line interface."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

from .config import DEFAULTS, find_config, load_config, state_paths
from .http import CsdnError, CsdnHttp
from .sync import SyncEngine


def _cfg(args) -> dict:
    return load_config(getattr(args, "config", None))


def cmd_init(args) -> int:
    target = Path(args.config).expanduser() if args.config else (Path.cwd() / "config.yaml")
    if target.exists() and not args.force:
        print(f"配置文件已存在: {target}（使用 --force 覆盖）")
    else:
        target.write_text(
            yaml.safe_dump(DEFAULTS, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        print(f"已写入配置: {target}")
    cfg = load_config(str(target))
    paths = state_paths(cfg)
    for key in ("site", "state", "raw", "backup", "reports", "posts", "assets"):
        paths[key].mkdir(parents=True, exist_ok=True)
    print(f"站点目录: {paths['site']}")
    print(f"状态目录: {paths['state']}")
    return 0


def cmd_login(args) -> int:
    cfg = _cfg(args)
    cookie_path = Path(cfg["cookie_file"])
    if not cookie_path.exists():
        print(f"Cookie 文件不存在: {cookie_path}")
        print("请从浏览器复制 blog.csdn.net 的 Cookie 保存到该文件（chmod 600）。")
        return 2
    http = CsdnHttp(cookie_path.read_text(encoding="utf-8"),
                    timeout=int(cfg.get("timeout", 30)),
                    delay=float(cfg.get("request_delay", 1.2)),
                    max_retries=int(cfg.get("max_retries", 3)))
    try:
        items, counts = http.get_article_list(page_size=20, max_pages=1)
    except CsdnError as e:
        print(f"登录态校验失败: {e}")
        return 1
    print("登录态有效")
    print(f"账号: {cfg['username']}")
    print(f"已发布(含私密): {counts.get('all_v2', '?')}  公开: {counts.get('db_new_publish', '?')}  "
          f"私密: {counts.get('private', '?')}  草稿: {counts.get('draft', '?')}（已排除）")
    return 0


def cmd_list(args) -> int:
    cfg = _cfg(args)
    cookie = Path(cfg["cookie_file"]).read_text(encoding="utf-8").strip()
    http = CsdnHttp(cookie, timeout=int(cfg.get("timeout", 30)),
                    delay=float(cfg.get("request_delay", 1.2)),
                    max_retries=int(cfg.get("max_retries", 3)))
    items, counts = http.get_article_list()
    if args.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return 0
    print(f"共 {len(items)} 篇（已发布，含私密；草稿已排除）")
    for x in sorted(items, key=lambda i: i.get("postTime", "")):
        vis = "私密" if str(x.get("status")) == "64" else "公开"
        fmt = "md" if x.get("editorType") == 1 else "富文本"
        print(f"{x['articleId']:>12}  {x.get('postTime','')[:19]}  {vis}  {fmt}  {x.get('title','')}")
    return 0


def cmd_pull(args) -> int:
    cfg = _cfg(args)
    engine = SyncEngine(cfg)
    ids = args.id or None
    try:
        report = engine.pull(ids=ids, force=args.force, dry_run=args.dry_run)
    except CsdnError as e:
        print(f"同步失败: {e}")
        return 1
    c = report["counts"]
    print(f"同步完成{'（dry-run，未写入）' if args.dry_run else ''}: "
          f"新增 {c['added']}  更新 {c['updated']}  跳过 {c['skipped']}  "
          f"失败 {c['failed']}  远端消失 {c['missing']}")
    if report.get("replaced_existing"):
        print(f"已备份并清理现有文章 {len(report['replaced_existing'])} 篇 -> {engine.paths['backup']}/pre-replace/")
    for key, label in (("added", "新增"), ("updated", "更新")):
        for x in report[key][:50]:
            extra = ""
            if x.get("source_format") == "richtext":
                extra = " [富文本转换]"
            print(f"  {label} {x['id']} {x.get('file','')}{extra}")
        if len(report[key]) > 50:
            print(f"  ... 其余 {len(report[key]) - 50} 篇见报告")
    for x in report["failed"]:
        print(f"  失败 {x['id']} {x.get('title','')}: {x['error']}")
    for x in report["missing"]:
        print(f"  远端消失 {x['id']} {x.get('title','')}（本地文件保留）")
    for w in report["warnings"][:20]:
        print(f"  提示: {w}")
    if report["warnings"] and len(report["warnings"]) > 20:
        print(f"  ... 其余 {len(report['warnings']) - 20} 条提示见报告")
    if not args.dry_run:
        print(f"报告: {engine.paths['reports']}")
    return 0 if not report["failed"] else 1


def cmd_verify(args) -> int:
    cfg = _cfg(args)
    engine = SyncEngine(cfg)
    res = engine.verify()
    print(f"本地缺失文件: {len(res['missing_files'])}")
    for x in res["missing_files"]:
        print(f"  {x['id']} {x['base']}:{x['file']}")
    print(f"本地被手改: {len(res['modified_locally'])}")
    for x in res["modified_locally"]:
        print(f"  {x['id']} {x['base']}:{x['file']}")
    return 0 if not res["missing_files"] else 1


def cmd_report(args) -> int:
    cfg = _cfg(args)
    paths = state_paths(cfg)
    reports = sorted(paths["reports"].glob("*.json"))
    if not reports:
        print("暂无同步报告")
        return 0
    latest = reports[-1]
    print(f"最近报告: {latest}")
    data = json.loads(latest.read_text(encoding="utf-8"))
    print(f"时间: {data.get('started')} -> {data.get('finished')}")
    print(f"结果: {data.get('counts')}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="csdn-sync", description="CSDN 博客 -> Jekyll 本地归档工具")
    p.add_argument("--config", help="配置文件路径（默认 ./config.yaml）")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("init", help="初始化配置文件与目录")
    s.add_argument("--force", action="store_true", help="覆盖已有配置")
    s.set_defaults(func=cmd_init)

    s = sub.add_parser("login", help="校验 Cookie 登录态")
    s.set_defaults(func=cmd_login)

    s = sub.add_parser("list", help="列出文章清单")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_list)

    s = sub.add_parser("pull", help="拉取/增量同步文章")
    s.add_argument("--id", action="append", help="指定文章 ID（可多次）")
    s.add_argument("--all", action="store_true", help="全量同步（默认）")
    s.add_argument("--dry-run", action="store_true", help="预览，不写入")
    s.add_argument("--force", action="store_true", help="忽略 hash，强制重写")
    s.set_defaults(func=cmd_pull)

    s = sub.add_parser("verify", help="校验本地文件与索引")
    s.set_defaults(func=cmd_verify)

    s = sub.add_parser("report", help="查看最近同步报告")
    s.set_defaults(func=cmd_report)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not find_config(args.config) and args.command not in ("init",):
        print("未找到配置文件，请先运行: csdn-sync init")
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
