"""Configuration loading."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

DEFAULTS: dict[str, Any] = {
    "username": "your_csdn_username",
    "cookie_file": "~/.csdn_cookie",
    "site_dir": "~/path/to/your-jekyll-site",
    "posts_dir": "_posts",
    "assets_dir": "assets/posts",
    "private_dir": "~/csdn-private-archive",
    "state_dir": ".csdn-sync",
    "download_images": True,
    "include_private": True,
    "include_drafts": False,
    "request_delay": 1.2,
    "max_retries": 3,
    "timeout": 30,
    "replace_existing": True,
}


def _expand(value: Any) -> Any:
    if isinstance(value, str):
        return str(Path(os.path.expanduser(value)).resolve()) if value.startswith(("~", "/")) else value
    return value


def find_config(explicit: str | None = None) -> Path | None:
    if explicit:
        p = Path(explicit).expanduser()
        return p if p.exists() else None
    for cand in (
        Path.cwd() / "config.yaml",
        Path(__file__).resolve().parent.parent / "config.yaml",
        Path.home() / ".config" / "csdn-sync" / "config.yaml",
    ):
        if cand.exists():
            return cand
    return None


def load_config(explicit: str | None = None) -> dict[str, Any]:
    cfg = dict(DEFAULTS)
    path = find_config(explicit)
    if path:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            raise SystemExit(f"配置文件格式错误: {path}")
        cfg.update(data)
    # normalize paths
    for key in ("cookie_file", "site_dir", "private_dir"):
        cfg[key] = _expand(cfg[key])
    return cfg


def state_paths(cfg: dict[str, Any]) -> dict[str, Path]:
    site = Path(cfg["site_dir"])
    state = site / cfg["state_dir"]
    return {
        "site": site,
        "posts": site / cfg["posts_dir"],
        "assets": site / cfg["assets_dir"],
        "state": state,
        "index": state / "index.json",
        "raw": state / "raw",
        "backup": state / "backup",
        "reports": state / "reports",
        "private_posts": Path(cfg["private_dir"]) / "_posts",
        "private_assets": Path(cfg["private_dir"]) / "assets" / "posts",
    }
