"""Markdown cleaning, Jekyll front-matter, image localization."""
from __future__ import annotations

import hashlib
import re
import tempfile
from pathlib import Path
from typing import Any, Callable

import yaml

MD_IMG_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(\s+\"[^\"]*\")?(\s*=\d+x\d+)?\)")
HTML_IMG_RE = re.compile(r"<img\b[^>]*?\bsrc=[\"']([^\"']+)[\"'][^>]*>", re.I)
HTML_IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.I)

EXT_BY_TYPE = {
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/png": "png",
    "image/gif": "gif",
    "image/webp": "webp",
    "image/svg+xml": "svg",
    "image/bmp": "bmp",
    "image/avif": "avif",
    "application/x-bmp": "bmp",
    "application/x-ms-bmp": "bmp",
}


def clean_markdown(md: str) -> str:
    """Normalize source markdown from CSDN."""
    if not md:
        return ""
    md = md.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    # CSDN TOC markers
    md = re.sub(r"^@\[TOC\][^\n]*\n?", "", md, flags=re.M)
    md = re.sub(r"^@\[TOC\]\([^)]*\)[^\n]*\n?", "", md, flags=re.M)
    md = _normalize_headings(md)
    lines = []
    for line in md.split("\n"):
        if line.endswith("  ") and line.strip():
            lines.append(line)
        else:
            lines.append(line.rstrip())
    md = "\n".join(lines)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip("\n") + ("\n" if md.strip() else "")


def _normalize_headings(md: str) -> str:
    """Ensure ATX headings outside code fences are separated by blank lines."""
    out: list[str] = []
    in_fence = False
    for line in md.split("\n"):
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            out.append(line)
            continue
        if not in_fence and re.match(r"^#{1,6}\s+\S", line):
            if out and out[-1].strip() != "":
                out.append("")
            out.append(line)
            out.append("")
        else:
            out.append(line)
    return "\n".join(out)


def slugify(title: str) -> str:
    t = (title or "").strip()
    t = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", t)
    t = re.sub(r"\s+", "-", t)
    t = re.sub(r"-{2,}", "-", t)
    t = t.strip("-. ")
    if len(t) > 80:
        t = t[:80].rstrip("-. ")
    return t or "untitled"


def parse_date(post_time: str) -> tuple[str, str]:
    """Return (YYYY-MM-DD, 'YYYY-MM-DD HH:MM:SS +0800')."""
    pt = (post_time or "").strip()
    m = re.match(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2}:\d{2}))?", pt)
    if not m:
        return "1970-01-01", "1970-01-01 00:00:00 +0800"
    day = m.group(1)
    hms = m.group(2) or "00:00:00"
    return day, f"{day} {hms} +0800"


def render_frontmatter(meta: dict[str, Any]) -> str:
    # drop empty optional values
    clean: dict[str, Any] = {}
    for k, v in meta.items():
        if v is None:
            continue
        if isinstance(v, (list, dict)) and not v:
            continue
        if isinstance(v, str) and not v:
            continue
        clean[k] = v
    dumped = yaml.safe_dump(clean, allow_unicode=True, sort_keys=False, default_flow_style=False)
    return "---\n" + dumped + "---\n"


def protect_liquid(body: str) -> str:
    if re.search(r"\{\{|\{%", body):
        return "{% raw %}\n" + body + ("\n" if not body.endswith("\n") else "") + "{% endraw %}\n"
    return body


def build_post(meta: dict[str, Any], body: str) -> str:
    return render_frontmatter(meta) + "\n" + protect_liquid(body)


def localize_single(
    url: str,
    article_id: str,
    assets_root: Path,
    *,
    url_prefix: str,
    referer: str,
    downloader: Callable[[str, Path, str], str],
) -> str | None:
    """Download one image and return its site path, or None."""
    if not url or not url.startswith(("http://", "https://")):
        return None
    clean_url = url.split("#", 1)[0]
    dest_dir = assets_root / str(article_id)
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=str(dest_dir), delete=False) as tf:
            tmp = Path(tf.name)
        ctype = downloader(clean_url, tmp, referer)
        data = tmp.read_bytes()
        digest = hashlib.sha256(data).hexdigest()[:12]
        ext = EXT_BY_TYPE.get(ctype.split(";")[0].strip().lower())
        if not ext:
            m = re.search(r"\.([A-Za-z0-9]{2,5})(?:$|[?#])", clean_url)
            ext = m.group(1).lower() if m else "png"
        existing = next((p for p in dest_dir.glob(f"{digest}.*") if p.is_file()), None)
        if existing:
            tmp.unlink(missing_ok=True)
            local = existing
        else:
            local = dest_dir / f"{digest}.{ext}"
            tmp.replace(local)
        return f"{url_prefix.rstrip('/')}/{article_id}/{local.name}"
    except Exception:  # noqa: BLE001
        return None


def localize_images(
    body: str,
    article_id: str,
    assets_root: Path,
    *,
    url_prefix: str,
    referer: str,
    downloader: Callable[[str, Path, str], str],
    enabled: bool = True,
) -> tuple[str, list[str], list[str]]:
    """Download images and rewrite links. Returns (new_body, warnings, downloaded)."""
    warnings: list[str] = []
    downloaded: list[str] = []
    if not enabled:
        return body, warnings, downloaded

    cache: dict[str, str] = {}
    dest_dir = assets_root / str(article_id)

    def fetch(url: str) -> str | None:
        if not url or url.startswith(("data:", "file:")):
            return None
        if url in cache:
            return cache[url]
        clean_url = url.split("#", 1)[0]
        if not clean_url.startswith(("http://", "https://")):
            return None
        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=str(dest_dir), delete=False) as tf:
                tmp = Path(tf.name)
            ctype = downloader(clean_url, tmp, referer)
            data = tmp.read_bytes()
            digest = hashlib.sha256(data).hexdigest()[:12]
            ext = EXT_BY_TYPE.get(ctype.split(";")[0].strip().lower())
            if not ext:
                m = re.search(r"\.([A-Za-z0-9]{2,5})(?:$|[?#])", clean_url)
                ext = m.group(1).lower() if m else "png"
            # dedupe by content hash
            existing = next((p for p in dest_dir.glob(f"{digest}.*") if p.is_file()), None)
            if existing:
                tmp.unlink(missing_ok=True)
                local = existing
            else:
                local = dest_dir / f"{digest}.{ext}"
                tmp.replace(local)
            rel = f"{url_prefix.rstrip('/')}/{article_id}/{local.name}"
            cache[url] = rel
            downloaded.append(local.name)
            return rel
        except Exception as e:  # noqa: BLE001
            warnings.append(f"图片下载失败 {url}: {e}")
            try:
                tmp.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
            return None

    # raw <img> tags -> markdown images
    def html_img_repl(m: re.Match[str]) -> str:
        tag = m.group(0)
        src_m = re.search(r'src=["\']([^"\']+)["\']', tag, re.I)
        alt_m = re.search(r'alt=["\']([^"\']*)["\']', tag, re.I)
        if not src_m:
            return ""
        return f"![{alt_m.group(1) if alt_m else ''}]({src_m.group(1)})"

    body = HTML_IMG_TAG_RE.sub(html_img_repl, body)

    def md_repl(m: re.Match[str]) -> str:
        alt, url, title = m.group(1), m.group(2), m.group(3) or ""
        size = (m.group(4) or "").strip().lstrip("=")
        local = fetch(url)
        if local is None:
            return m.group(0)
        if size and re.fullmatch(r"\d+x\d+", size):
            w, h = size.split("x")
            return f'<img src="{local}" alt="{alt}" width="{w}" height="{h}">'
        return f"![{alt}]({local}{title})"

    body = MD_IMG_RE.sub(md_repl, body)
    return body, warnings, downloaded
