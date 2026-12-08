"""Build-log posts for @UnderTheRugIO, sent to the admin bot one a day to post by hand (nothing is posted to X).

The queue is `buildlog/posts.md` (shipped with the code): each `## #N title` section holds the post as a `>` quote
and an `Image: build-log-N.png` line (from `buildlog/images/`). Add a post by appending a section and its image;
it goes out after the ones before it. Which posts were sent is kept in the usage DB (kv `buildlog:sent`).
Stdlib only.
"""
from __future__ import annotations

import re
from pathlib import Path

DIR = Path(__file__).with_name("buildlog")
SECTION = re.compile(r"^## #(\d+) ([^\n]*)\n\n((?:>[^\n]*\n)+)(.*?)(?=^## #|\Z)", re.M | re.S)
IMAGE = re.compile(r"Image:\s*(build-log-[\w-]+\.png)")


def posts(path: Path | None = None) -> list[dict]:
    """[{n, title, text, image (file name or None)}], in number order."""
    try:
        md = (path or DIR / "posts.md").read_text()
    except OSError:
        return []
    out = []
    for m in SECTION.finditer(md):
        text = "\n".join(re.sub(r"^> ?", "", ln) for ln in m.group(3).rstrip("\n").splitlines()).strip()
        img = IMAGE.search(m.group(4))
        out.append({"n": int(m.group(1)), "title": m.group(2).strip(), "text": text,
                    "image": img.group(1) if img else None})
    return sorted(out, key=lambda p: p["n"])


def image(name: str | None, root: Path | None = None) -> bytes | None:
    if not name or "/" in name or "\\" in name:
        return None
    try:
        return ((root or DIR) / "images" / name).read_bytes()
    except OSError:
        return None
