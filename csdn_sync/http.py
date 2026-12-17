"""CSDN HTTP access via curl (TLS fingerprint friendly) + X-Ca signing."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import random
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

# Console / editor API gateway
BIZ_ORIGIN = "https://bizapi.csdn.net"
BIZ_KEY = "203803574"
BIZ_SECRET = "9znpamsyl2c7cdrr9sas0le9vbc3r6ba"

# Management console API gateway
WEB_ORIGIN = "https://web-api.csdn.net"
WEB_KEY = "171297562"
WEB_SECRET = "FRvlb8KWlUsI3wIMqlwBNXvMHyLw2dkW"

ACCEPT = "application/json, text/plain, */*"


class CsdnError(RuntimeError):
    pass


class CsdnHttp:
    def __init__(self, cookie: str, timeout: int = 30, delay: float = 1.2, max_retries: int = 3):
        cookie = (cookie or "").strip()
        if not cookie:
            raise CsdnError("Cookie 为空")
        if "\n" in cookie:
            cookie = cookie.replace("\n", " ").strip()
        self.cookie = cookie
        self.timeout = timeout
        self.delay = delay
        self.max_retries = max_retries

    # ---------- low level ----------
    def _curl(self, url: str, headers: dict[str, str] | None = None,
              binary_out: str | None = None) -> tuple[int, str, str]:
        """Run curl. Returns (http_code, body_text_or_empty, content_type)."""
        cmd = [
            "curl", "-sL", "-m", str(self.timeout), "-A", UA,
            "-H", f"Cookie: {self.cookie}",
            "-H", "Accept-Language: zh-CN,zh;q=0.9,en;q=0.8",
        ]
        for k, v in (headers or {}).items():
            cmd += ["-H", f"{k}: {v}"]
        if binary_out:
            cmd += ["-o", binary_out, "-w", "%{http_code}|%{content_type}"]
        else:
            cmd += ["-w", "\n__HTTP__%{http_code}|%{content_type}"]
        cmd.append(url)
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if binary_out:
            code, _, ctype = proc.stdout.partition("|")
            return int(code or 0), "", ctype.strip()
        out = proc.stdout
        if "\n__HTTP__" in out:
            body, _, tail = out.rpartition("\n__HTTP__")
            code, _, ctype = tail.partition("|")
            return int(code or 0), body, ctype.strip()
        return 0, out, ""

    def _signed_get(self, origin: str, key: str, secret: str, path: str,
                    params: dict[str, Any] | None, *, timestamp: bool,
                    referer: str) -> tuple[int, str]:
        params = {k: str(v) for k, v in (params or {}).items() if v is not None}
        nonce = str(uuid.uuid4())
        hdr: dict[str, str] = {"x-ca-key": key, "x-ca-nonce": nonce}
        if timestamp:
            hdr["x-ca-timestamp"] = str(int(time.time() * 1000))
        names = list(hdr.keys())
        hdr_lines = "".join(f"{k}:{hdr[k]}\n" for k in names)
        qs = "&".join(
            f"{k}={params[k]}" if params[k] != "" else k for k in sorted(params)
        )
        sign_str = f"GET\n{ACCEPT}\n\n\n\n{hdr_lines}{path}" + (f"?{qs}" if qs else "")
        sig = base64.b64encode(
            hmac.new(secret.encode(), sign_str.encode(), hashlib.sha256).digest()
        ).decode()
        headers = {
            "Accept": ACCEPT,
            "Referer": referer,
            "Origin": f"https://{referer.split('/')[2]}",
            "X-Ca-Key": key,
            "X-Ca-Nonce": nonce,
            "X-Ca-Signature": sig,
            "X-Ca-Signature-Headers": ",".join(names),
        }
        if timestamp:
            headers["X-Ca-Timestamp"] = hdr["x-ca-timestamp"]
        url = origin + path + (f"?{qs}" if qs else "")
        return self._get_json(url, headers)

    def _get_json(self, url: str, headers: dict[str, str]) -> tuple[int, str]:
        last_err = ""
        for attempt in range(1, self.max_retries + 1):
            code, body, _ = self._curl(url, headers)
            if code == 200 and body.lstrip().startswith("{"):
                return code, body
            if code == 200 and body.lstrip().startswith("<"):
                last_err = "触发 CSDN WAF 安全验证（返回 HTML 页面），请稍后重试或更新 Cookie"
            else:
                last_err = f"HTTP {code}: {body[:200]!r}"
            if attempt < self.max_retries:
                time.sleep(min(8.0, 2.0 * attempt) + random.uniform(0, 1.5))
        raise CsdnError(f"请求失败 {url}: {last_err}")

    # ---------- APIs ----------
    def get_article_list(self, *, status: str = "all_v2", page_size: int = 20,
                         max_pages: int = 100) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Console article list (published incl. private, no drafts for all_v2)."""
        items: list[dict[str, Any]] = []
        counts: dict[str, Any] = {}
        page = 1
        while page <= max_pages:
            _, body = self._signed_get(
                WEB_ORIGIN, WEB_KEY, WEB_SECRET,
                "/blog/phoenix/console/v1/article/list",
                {"page": page, "pageSize": page_size, "status": status},
                timestamp=True,
                referer="https://mp.csdn.net/mp_blog/manage/article",
            )
            data = json.loads(body)
            if data.get("code") != 200:
                raise CsdnError(f"获取文章列表失败: {data.get('message') or body[:200]}")
            d = data["data"]
            counts = d.get("count", {})
            lst = d.get("list") or []
            items.extend(lst)
            total = counts.get("all_v2", counts.get("all", 0)) or 0
            if not lst or len(items) >= total:
                break
            page += 1
            time.sleep(self.delay + random.uniform(0, 0.6))
        return items, counts

    def get_article(self, article_id: str | int) -> dict[str, Any]:
        _, body = self._signed_get(
            BIZ_ORIGIN, BIZ_KEY, BIZ_SECRET,
            "/blog-console-api/v3/editor/getArticle",
            {"id": str(article_id)},
            timestamp=False,
            referer=f"https://editor.csdn.net/md/?articleId={article_id}",
        )
        data = json.loads(body)
        if data.get("code") != 200:
            raise CsdnError(f"获取文章 {article_id} 失败: {data.get('message') or body[:200]}")
        d = data.get("data") or {}
        if not d:
            raise CsdnError(f"文章 {article_id} 内容为空")
        return d

    def download_image(self, url: str, dest: Path, referer: str) -> str:
        """Download an image to dest. Returns content-type. Raises on failure."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        last = ""
        for attempt in range(1, self.max_retries + 1):
            with tempfile.NamedTemporaryFile(dir=str(dest.parent), delete=False) as tf:
                tmp = Path(tf.name)
            code, _, ctype = self._curl(
                url, {"Referer": referer, "Accept": "image/avif,image/webp,image/*,*/*;q=0.8"},
                binary_out=str(tmp),
            )
            size = tmp.stat().st_size if tmp.exists() else 0
            ok_type = ctype.startswith("image/") or ctype.split(";")[0].strip().lower() in {
                "application/x-bmp", "application/x-ms-bmp", "application/octet-stream", "binary/octet-stream",
            }
            if code == 200 and size > 0 and ok_type:
                tmp.replace(dest)
                return ctype
            last = f"HTTP {code}, type={ctype}, size={size}"
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            if attempt < self.max_retries:
                time.sleep(1.5 * attempt)
        raise CsdnError(f"图片下载失败 {url}: {last}")
