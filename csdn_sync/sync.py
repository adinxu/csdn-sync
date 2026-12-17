"""Sync engine: CSDN -> local Jekyll markdown (one-way)."""
from __future__ import annotations

import hashlib
import json
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import state_paths
from .html2md import html_to_markdown
from .http import CsdnError, CsdnHttp
from .writer import (
    build_post,
    clean_markdown,
    localize_images,
    localize_single,
    parse_date,
    slugify,
)

STATE_VERSION = 1
CONVERTER_VERSION = 1


def _sha256(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class SyncEngine:
    def __init__(self, cfg: dict[str, Any]):
        self.cfg = cfg
        self.paths = state_paths(cfg)
        cookie = Path(cfg["cookie_file"]).read_text(encoding="utf-8").strip()
        self.http = CsdnHttp(
            cookie,
            timeout=int(cfg.get("timeout", 30)),
            delay=float(cfg.get("request_delay", 1.2)),
            max_retries=int(cfg.get("max_retries", 3)),
        )
        self.state = self._load_state()

    # ---------- state ----------
    def _load_state(self) -> dict[str, Any]:
        p = self.paths["index"]
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("articles"), dict):
                    return data
            except Exception:  # noqa: BLE001
                pass
        return {"version": STATE_VERSION, "initialized": False, "articles": {}}

    def _save_state(self) -> None:
        p = self.paths["index"]
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(p)

    # ---------- setup ----------
    def ensure_dirs(self) -> None:
        for key in ("state", "raw", "backup", "reports", "posts", "assets"):
            self.paths[key].mkdir(parents=True, exist_ok=True)
        if self.cfg.get("include_private", True):
            self.paths["private_posts"].mkdir(parents=True, exist_ok=True)
            self.paths["private_assets"].mkdir(parents=True, exist_ok=True)
        self._ensure_gitignore()

    def _ensure_gitignore(self) -> None:
        gi = self.paths["site"] / ".gitignore"
        entry = self.cfg["state_dir"].strip("/") + "/"
        lines: list[str] = []
        if gi.exists():
            lines = gi.read_text(encoding="utf-8").splitlines()
        if entry not in [l.strip() for l in lines]:
            lines.append(entry)
            gi.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # ---------- helpers ----------
    def _post_path(self, is_private: bool) -> Path:
        return self.paths["private_posts"] if is_private else self.paths["posts"]

    def _assets_root(self, is_private: bool) -> Path:
        return self.paths["private_assets"] if is_private else self.paths["assets"]

    def _url_prefix(self, is_private: bool) -> str:
        if is_private:
            return "../assets/posts"
        return "/" + self.cfg["assets_dir"].strip("/")

    def _owner_of(self, rel: str, base: str) -> str | None:
        for aid, st in self.state["articles"].items():
            if st.get("file") == rel and st.get("base") == base:
                return aid
        return None

    def _backup_file(self, path: Path, article_id: str) -> None:
        if not path.exists():
            return
        dest_dir = self.paths["backup"] / str(article_id)
        dest_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.copy2(path, dest_dir / f"{stamp}-{path.name}")

    def _replace_existing_posts(self) -> list[str]:
        """Move untracked existing _posts/*.md to backup/pre-replace/."""
        moved: list[str] = []
        posts_dir = self.paths["posts"]
        if not posts_dir.exists():
            return moved
        tracked = {
            st.get("file") for st in self.state["articles"].values() if st.get("base") == "site"
        }
        dest = self.paths["backup"] / "pre-replace" / datetime.now().strftime("%Y%m%d-%H%M%S")
        for f in sorted(posts_dir.glob("*.md")):
            rel = f"{self.cfg['posts_dir'].strip('/')}/{f.name}"
            if rel in tracked:
                continue
            dest.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), str(dest / f.name))
            moved.append(f.name)
        return moved

    def _target_filename(self, day: str, title: str, article_id: str,
                         is_private: bool, prev: dict[str, Any] | None) -> tuple[str, str]:
        """Return (rel_path, filename)."""
        base = "private" if is_private else "site"
        posts_dir = self.cfg["posts_dir"].strip("/") if not is_private else "_posts"
        slug = slugify(title)
        filename = f"{day}-{slug}.md"
        rel = f"{posts_dir}/{filename}"
        existing = self._post_path(is_private) / filename
        if prev and prev.get("file") == rel and prev.get("base") == base:
            return rel, filename
        if existing.exists():
            owner = self._owner_of(rel, base)
            if owner is not None and owner != str(article_id):
                filename = f"{day}-{slug}-{article_id}.md"
                rel = f"{posts_dir}/{filename}"
        return rel, filename

    # ---------- pull ----------
    def pull(self, ids: list[str] | None = None, *, force: bool = False,
             dry_run: bool = False) -> dict[str, Any]:
        self.ensure_dirs()
        report: dict[str, Any] = {
            "started": _now(),
            "finished": None,
            "mode": "ids" if ids else "all",
            "dry_run": dry_run,
            "added": [],
            "updated": [],
            "skipped": [],
            "failed": [],
            "missing": [],
            "warnings": [],
            "replaced_existing": [],
        }

        items, counts = self.http.get_article_list()
        by_id = {str(x["articleId"]): x for x in items}

        if ids:
            selected = []
            for i in ids:
                i = str(i)
                if i not in by_id:
                    raise CsdnError(f"文章 {i} 不在已发布列表中（可能已删除/为草稿）")
                selected.append(by_id[i])
        else:
            selected = items

        # first-run: clear existing untracked posts
        if (self.cfg.get("replace_existing", True) and not self.state.get("initialized")
                and ids is None and not dry_run):
            moved = self._replace_existing_posts()
            report["replaced_existing"] = moved
            self.state["initialized"] = True

        for item in selected:
            aid = str(item["articleId"])
            prev = self.state["articles"].get(aid)
            title = item.get("title") or ""
            try:
                data = self.http.get_article(aid)
                title = data.get("title") or title
                post_time = item.get("postTime") or ""
                day, date_str = parse_date(post_time)
                visibility = str(data.get("read_type") or "")
                if not visibility:
                    visibility = "private" if str(item.get("status")) == "64" else "public"
                is_private = visibility == "private"
                if is_private and not self.cfg.get("include_private", True):
                    report["skipped"].append({"id": aid, "title": title, "reason": "private"})
                    continue

                md_src = (data.get("markdowncontent") or "").strip()
                if int(data.get("editor_type") or 0) == 1 and md_src:
                    source_format = "markdown"
                    raw_md = data.get("markdowncontent") or ""
                else:
                    source_format = "richtext"
                    raw_md = html_to_markdown(data.get("content") or "")
                    if not dry_run:
                        raw_dir = self.paths["raw"]
                        raw_dir.mkdir(parents=True, exist_ok=True)
                        (raw_dir / f"{aid}.html").write_text(
                            data.get("content") or "", encoding="utf-8"
                        )
                cleaned = clean_markdown(raw_md)
                remote_hash = _sha256(cleaned)

                base = "private" if is_private else "site"
                posts_root = self._post_path(is_private)
                target_guess = None
                if prev and prev.get("base") == base:
                    target_guess = self.paths["site"] / prev["file"] if base == "site" else Path(self.cfg["private_dir"]) / prev["file"]

                # skip if unchanged and file exists
                if (not force and prev and prev.get("remote_hash") == remote_hash
                        and target_guess is not None and target_guess.exists()):
                    report["skipped"].append({"id": aid, "title": title, "reason": "unchanged"})
                    time.sleep(self.cfg.get("request_delay", 1.2) * 0.3)
                    continue

                rel, filename = self._target_filename(day, title, aid, is_private, prev)
                target = posts_root / filename
                csdn_url = f"https://blog.csdn.net/{self.cfg['username']}/article/details/{aid}"

                categories = [c.strip() for c in (data.get("categories") or "").split(",") if c.strip()]
                tags = [t.strip() for t in (data.get("tags") or "").split(",") if t.strip()]

                body = cleaned
                localize_enabled = bool(self.cfg.get("download_images", True)) and not dry_run
                body, warnings, downloaded = localize_images(
                    body, aid, self._assets_root(is_private),
                    url_prefix=self._url_prefix(is_private),
                    referer=csdn_url,
                    downloader=self.http.download_image,
                    enabled=localize_enabled,
                )
                report["warnings"].extend(warnings)

                meta: dict[str, Any] = {
                    "title": title,
                    "date": date_str,
                    "categories": categories,
                    "tags": tags,
                    "csdn_id": int(aid) if aid.isdigit() else aid,
                    "csdn_url": csdn_url,
                    "csdn_type": data.get("type") or "original",
                    "csdn_visibility": visibility,
                    "source_format": source_format,
                }
                if localize_enabled:
                    cover = None
                    covers = item.get("coverImage") or data.get("cover_images") or []
                    if isinstance(covers, str):
                        covers = [covers]
                    if covers:
                        cover = localize_single(
                            str(covers[0]), aid, self._assets_root(is_private),
                            url_prefix=self._url_prefix(is_private),
                            referer=csdn_url, downloader=self.http.download_image,
                        )
                    if cover:
                        meta["cover"] = cover

                content = build_post(meta, body)

                if dry_run:
                    action = "updated" if prev else "added"
                    report[action].append({"id": aid, "title": title, "file": rel})
                    time.sleep(self.cfg.get("request_delay", 1.2) * 0.3)
                    continue

                # local manual-edit detection
                if prev and target_guess and target_guess.exists():
                    try:
                        cur = _sha256(target_guess.read_bytes())
                        if prev.get("local_hash") and cur != prev.get("local_hash"):
                            report["warnings"].append(
                                f"文章 {aid} 本地有手改，已备份后覆盖: {target_guess.name}"
                            )
                    except OSError:
                        pass

                # backup and write
                if target.exists():
                    self._backup_file(target, aid)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
                if prev and prev.get("file") and prev.get("file") != rel:
                    old = (self.paths["site"] / prev["file"]) if prev.get("base") == "site" else (Path(self.cfg["private_dir"]) / prev["file"])
                    if old.exists() and old.resolve() != target.resolve():
                        old.unlink(missing_ok=True)

                self.state["articles"][aid] = {
                    "file": rel,
                    "base": base,
                    "remote_hash": remote_hash,
                    "local_hash": _sha256(content.encode("utf-8")),
                    "synced_at": _now(),
                    "source_format": source_format,
                    "visibility": visibility,
                    "title": title,
                    "post_time": post_time,
                    "converter_version": CONVERTER_VERSION,
                }
                action = "updated" if prev else "added"
                report[action].append({
                    "id": aid, "title": title, "file": rel,
                    "source_format": source_format, "visibility": visibility,
                    "images": len(downloaded),
                })
                time.sleep(self.cfg.get("request_delay", 1.2))
            except Exception as e:  # noqa: BLE001
                report["failed"].append({"id": aid, "title": title, "error": str(e)})

        # missing detection on full pull
        if ids is None:
            for aid, st in self.state["articles"].items():
                if aid not in by_id:
                    report["missing"].append({"id": aid, "title": st.get("title", "")})

        report["finished"] = _now()
        report["counts"] = {
            k: len(report[k]) for k in ("added", "updated", "skipped", "failed", "missing")
        }
        if not dry_run:
            self._save_state()
            self._write_report(report)
        return report

    def _write_report(self, report: dict[str, Any]) -> None:
        d = self.paths["reports"]
        d.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        (d / f"{stamp}.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # ---------- verify ----------
    def verify(self) -> dict[str, Any]:
        missing_files = []
        modified = []
        for aid, st in self.state["articles"].items():
            base = st.get("base", "site")
            p = (self.paths["site"] / st["file"]) if base == "site" else (Path(self.cfg["private_dir"]) / st["file"])
            if not p.exists():
                missing_files.append({"id": aid, "file": st.get("file"), "base": base})
                continue
            cur = _sha256(p.read_bytes())
            if st.get("local_hash") and cur != st.get("local_hash"):
                modified.append({"id": aid, "file": st.get("file"), "base": base})
        return {"missing_files": missing_files, "modified_locally": modified}
