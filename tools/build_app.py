#!/usr/bin/env python3
"""Build dist/Lurk.html: the prototype as one file with all data inside.

It opens with a double-click (no server, works offline). History and saved
items are kept in the browser's local storage on that device.

    python3 tools/build_app.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "prototype"
OUT = ROOT / "dist" / "Lurk.html"


def load(name):
    p = SRC / f"{name}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


def main():
    html = (SRC / "index.html").read_text(encoding="utf-8")
    data = {n: load(n) for n in ("brands", "products", "resale")}
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    marker = "<script>\n{"
    if html.count(marker) != 1:
        raise SystemExit("index.html: app script not found")
    cfg_tag = '<script src="config.js"></script>'
    cfg = (SRC / "config.js").read_text(encoding="utf-8") if (SRC / "config.js").exists() else ""
    cfg = cfg.replace("</", "<\\/")
    html = html.replace(cfg_tag, "<script>" + cfg + "</script>", 1)
    html = html.replace(marker, f"<script>window.LURK_DATA={blob};</script>\n{marker}", 1)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(html, encoding="utf-8")
    print(f"{OUT.relative_to(ROOT)}: {OUT.stat().st_size / 1e6:.1f} MB, "
          + ", ".join(f"{k} {len(v)}" for k, v in data.items()))


if __name__ == "__main__":
    main()
