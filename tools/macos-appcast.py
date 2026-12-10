#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Sign a release DMG for Sparkle and write the update feed (appcast.xml).

The feed holds one item, the release itself; the app reads it from the
latest GitHub release. The EdDSA signature is made with Sparkle's
sign_update and checked against packaging/macos/sparkle-public-key.txt
before the feed is written, so a wrong key fails the release instead of
every later update.
"""
import argparse
import base64
from email.utils import formatdate
from pathlib import Path
import plistlib
import re
import subprocess
import tempfile
from xml.sax.saxutils import escape, quoteattr

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_KEY = ROOT / "packaging/macos/sparkle-public-key.txt"
# SubjectPublicKeyInfo of an Ed25519 key, followed by the 32 key bytes.
ED25519_SPKI = bytes.fromhex("302a300506032b6570032100")


def app_info(dmg):
    """Info.plist of the LinCUPL.app inside the disk image."""
    with tempfile.TemporaryDirectory(prefix="lincupl-appcast-") as temporary:
        mount = Path(temporary) / "mount"
        subprocess.run(["hdiutil", "attach", "-readonly", "-noautoopen", "-nobrowse",
                        "-mountpoint", str(mount), str(dmg)], check=True, stdout=subprocess.DEVNULL)
        try:
            return plistlib.loads((mount / "LinCUPL.app/Contents/Info.plist").read_bytes())
        finally:
            subprocess.run(["hdiutil", "detach", str(mount)], check=False, stdout=subprocess.DEVNULL)


def sign(sign_update, key_file, dmg):
    reply = subprocess.run([str(sign_update), "--ed-key-file", str(key_file), str(dmg)],
                           check=True, text=True, capture_output=True).stdout
    signature = re.search(r'sparkle:edSignature="([^"]+)"', reply)
    length = re.search(r'length="(\d+)"', reply)
    if not signature or not length:
        raise RuntimeError(f"Unexpected sign_update output: {reply.strip()}")
    return signature.group(1), int(length.group(1))


def check_signature(dmg, signature):
    key = base64.b64decode(PUBLIC_KEY.read_text().strip())
    if len(key) != 32:
        raise RuntimeError(f"{PUBLIC_KEY} is not an Ed25519 public key")
    with tempfile.TemporaryDirectory(prefix="lincupl-appcast-") as temporary:
        work = Path(temporary)
        (work / "public.der").write_bytes(ED25519_SPKI + key)
        (work / "signature").write_bytes(base64.b64decode(signature))
        result = subprocess.run(["openssl", "pkeyutl", "-verify", "-pubin", "-keyform", "DER",
                                 "-inkey", str(work / "public.der"), "-rawin", "-in", str(dmg),
                                 "-sigfile", str(work / "signature")], text=True, capture_output=True)
    if result.returncode != 0:
        raise RuntimeError("The update signature does not match the app's public key "
                           f"({PUBLIC_KEY.name}): {result.stdout.strip()} {result.stderr.strip()}")


def appcast(info, url, notes, signature, length):
    version, short = info["CFBundleVersion"], info["CFBundleShortVersionString"]
    return f"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle">
  <channel>
    <title>LinCUPL</title>
    <link>https://github.com/reinauer/LinCUPL</link>
    <description>LinCUPL updates</description>
    <language>en</language>
    <item>
      <title>LinCUPL {escape(short)}</title>
      <pubDate>{formatdate(usegmt=True)}</pubDate>
      <sparkle:version>{escape(version)}</sparkle:version>
      <sparkle:shortVersionString>{escape(short)}</sparkle:shortVersionString>
      <sparkle:minimumSystemVersion>{escape(info["LSMinimumSystemVersion"])}</sparkle:minimumSystemVersion>
      <sparkle:fullReleaseNotesLink>{escape(notes)}</sparkle:fullReleaseNotesLink>
      <enclosure url={quoteattr(url)} length="{length}" type="application/octet-stream"
                 sparkle:edSignature={quoteattr(signature)}/>
    </item>
  </channel>
</rss>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("dmg", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--url", required=True, help="Download URL of the DMG in the release")
    parser.add_argument("--notes", required=True, help="Release page shown as the release notes")
    parser.add_argument("--sign-update", type=Path, required=True, help="Sparkle's bin/sign_update")
    parser.add_argument("--ed-key-file", type=Path, required=True, help="EdDSA private key, base64")
    args = parser.parse_args()
    info = app_info(args.dmg)
    if not info.get("SUFeedURL") or not info.get("SUPublicEDKey"):
        raise SystemExit("The app in this DMG has no Sparkle feed or key")
    if info["SUPublicEDKey"] != PUBLIC_KEY.read_text().strip():
        raise SystemExit("The app's SUPublicEDKey differs from packaging/macos/sparkle-public-key.txt")
    signature, length = sign(args.sign_update, args.ed_key_file, args.dmg)
    check_signature(args.dmg, signature)
    args.output.write_text(appcast(info, args.url, args.notes, signature, length))
    print(f"{args.output}: LinCUPL {info['CFBundleShortVersionString']}, {length} bytes, signature checked")


if __name__ == "__main__":
    main()
