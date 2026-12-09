#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Assemble the project website and WebCUPL under one static document root."""

import argparse
from html import escape
import json
import re
import shutil
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
RELEASES = "https://github.com/reinauer/LinCUPL/releases/latest"


def download_section(release=None, mac_app_store_url=""):
    """Render published assets at build time; visitors make no API requests."""
    if mac_app_store_url:
        parsed = urlsplit(mac_app_store_url)
        if (parsed.scheme != "https" or parsed.netloc != "apps.apple.com"
                or not re.search(r"/id\d+/?$", parsed.path)):
            raise ValueError("Use the public https://apps.apple.com listing URL")
    assets = (release or {}).get("assets", [])
    platforms = [
        ("Mac", [("macos-universal.dmg", "Intel and Apple Silicon · DMG"),
                 ("macos-arm64.tar.gz", "Apple Silicon · tar.gz"),
                 ("macos-x86_64.tar.gz", "Intel · tar.gz")]),
        ("Linux", [("linux-x86_64.tar.gz", "x86-64 · tar.gz")]),
        ("Windows", [("windows-x86_64.zip", "x86-64 · ZIP")]),
    ]
    options = []
    for platform, variants in platforms:
        url, detail, label = RELEASES, "Choose an archive on GitHub.", f"Browse {platform} downloads"
        for suffix, description in variants:
            asset = next((asset for asset in assets
                          if asset.get("name", "").startswith("lincupl-")
                          and asset["name"].endswith("-" + suffix)), None)
            if not asset:
                continue
            candidate = asset.get("browser_download_url", "")
            parsed = urlsplit(candidate)
            if (parsed.scheme != "https" or parsed.netloc != "github.com"
                    or not parsed.path.startswith("/reinauer/LinCUPL/releases/download/")):
                raise ValueError("Release assets must belong to the LinCUPL GitHub repository")
            url, detail, label = candidate, description, f"Download for {platform}"
            break
        store = (f'<a class="app-store-link" href="{escape(mac_app_store_url, quote=True)}">'
                 'Get it on the Mac App Store</a>') if platform == "Mac" and mac_app_store_url else ""
        options.append(f'<article class="download-option"><h3>{platform}</h3>'
                       f'<p>{detail}</p><a class="button secondary" href="{escape(url, quote=True)}">'
                       f'{label}</a>{store}</article>')
    tag = (release or {}).get("tag_name", "")
    published = f'Latest release: {escape(tag)}. ' if tag else ""
    return ('<div class="download-options">' + ''.join(options) + '</div>'
            f'<p class="download-release">{published}<a href="{RELEASES}">'
            'Release notes, checksums and all downloads</a></p>')


def assemble(app: Path, destination: Path, release=None, mac_app_store_url="") -> None:
    app, destination = app.resolve(), destination.resolve()
    if app == destination or app in destination.parents or destination in app.parents:
        raise ValueError("Application and website directories must be separate")
    if not (app / "index.html").is_file() or not (app / "service-worker.js").is_file():
        raise ValueError("Build the complete static WebCUPL application first")
    if destination.exists() and any(destination.iterdir()):
        raise ValueError("Use an empty output directory for each website build")
    version = re.search(r"project\(lincupl\s+VERSION\s+([\d.]+)",
                        (ROOT / "CMakeLists.txt").read_text()).group(1)
    downloads = download_section(release, mac_app_store_url)
    destination.mkdir(parents=True, exist_ok=True)
    for source in (ROOT / "site").iterdir():
        if source.is_file():
            (destination / source.name).write_text(
                source.read_text().replace("@VERSION@", version).replace("@DOWNLOADS@", downloads))
    assets = destination / "assets"
    assets.mkdir()
    for source, name in [
        ("doc/images/webcupl.png", "webcupl.png"),
        ("doc/images/lincupl.png", "lincupl-desktop.png"),
        ("src/gui/common/icons/png/lincupl-128.png", "lincupl.png"),
    ]:
        shutil.copyfile(ROOT / source, assets / name)
    shutil.copytree(app, destination / "playground")
    (destination / ".nojekyll").touch()
    print(f"LinCUPL {version} website: {destination}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("application", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--release-json", type=Path, help="GitHub latest-release API response")
    parser.add_argument("--mac-app-store-url", default="", help="Public Mac App Store listing URL")
    args = parser.parse_args()
    release = json.loads(args.release_json.read_text()) if args.release_json else None
    assemble(args.application, args.destination, release, args.mac_app_store_url)
