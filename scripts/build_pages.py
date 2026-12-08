#!/usr/bin/env python3
"""Stage only the files needed by the GitHub Pages frontend."""
import argparse
from html import escape
import os
from pathlib import Path
from shutil import copy2, copytree
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
META = '<meta name="bfm-api-base" content="">'


def build(destination, base, *, attention_dir=None):
    base = base.strip().rstrip("/")
    url = urlsplit(base)
    if (url.scheme != "https" or not url.hostname or url.username or url.password
            or url.path or url.query or url.fragment or any(char.isspace() for char in base)):
        raise ValueError("Set the BFM_API_BASE repository variable to the HTTPS origin of the API.")
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    if META not in html:
        raise ValueError("The API configuration placeholder is missing in index.html.")
    destination.mkdir(parents=True, exist_ok=False)
    (destination / "index.html").write_text(
        html.replace(META, f'<meta name="bfm-api-base" content="{escape(base, quote=True)}">', 1),
        encoding="utf-8",
    )
    for name in (".nojekyll", "app.js", "styles.css", "README.md", "history.html", "history.js"):
        copy2(ROOT / name, destination / name)
    copytree(ROOT / "assets", destination / "assets")
    (destination / "data").mkdir()
    copy2(ROOT / "data/demo.js", destination / "data/demo.js")
    if attention_dir is not None:
        for name in ("attention.json", "attention.csv"):
            copy2(attention_dir / name, destination / "data" / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new directory for the static site")
    parser.add_argument("--attention-dir", type=Path, help="directory with the historical attention outputs")
    args = parser.parse_args()
    try:
        build(args.out, os.environ.get("BFM_API_BASE", ""), attention_dir=args.attention_dir)
    except ValueError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
