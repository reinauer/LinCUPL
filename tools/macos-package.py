#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Assemble and sign the native LinCUPL application and its private runtime."""
import argparse
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "cmake/macos-qt.json").read_text())
TOOLS = ("lincupl", "linsim", "cupl", "csim", "cbld", "backpin", "cfitr",
         "jedinspect", "jededit", "jedcompare", "jedsim", "fit1502", "fit1504", "fit1508")
MAGIC = {bytes.fromhex(value) for value in
         ("feedface", "feedfacf", "cefaedfe", "cffaedfe", "cafebabe", "bebafeca", "cafebabf", "bfbafeca")}


def run(*args, capture=False, **kwargs):
    result = subprocess.run([str(arg) for arg in args], check=True, text=True,
                            stdout=subprocess.PIPE if capture else None, **kwargs)
    return result.stdout if capture else None


def macho_files(root):
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            with path.open("rb") as stream:
                if stream.read(4) in MAGIC:
                    yield path


def dependencies(path):
    text = run("otool", "-L", path, capture=True)
    return set(line.strip().split(" (", 1)[0] for line in text.splitlines()
               if line.startswith("\t"))


def rpaths(path):
    return set(re.findall(r"cmd LC_RPATH\n.*?\n\s*path (.*?) \(offset",
                          run("otool", "-l", path, capture=True)))


def version_tuple(value):
    return tuple((list(map(int, value.split("."))) + [0, 0])[:3])


def verify(app):
    """Check every architecture, including the frameworks and Qt plugins."""
    contents = app / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    target = version_tuple(info["LSMinimumSystemVersion"])
    expected_arches = set(CONFIG["architectures"])
    binaries = list(macho_files(contents))
    if not binaries:
        raise RuntimeError("No Mach-O executables found")
    for path in binaries:
        arches = set(run("lipo", "-archs", path, capture=True).split())
        if not expected_arches.issubset(arches):
            raise RuntimeError(f"Missing architectures in {path}: {expected_arches - arches}")
        commands = run("otool", "-l", path, capture=True)
        minimums = re.findall(r"\bminos (\d+(?:\.\d+)*)", commands)
        minimums += re.findall(r"cmd LC_VERSION_MIN_MACOSX\n\s*cmdsize \d+\n\s*version (\S+)", commands)
        if len(minimums) != len(arches) or any(version_tuple(v) > target for v in minimums):
            raise RuntimeError(f"Invalid macOS deployment versions in {path}: {minimums}")
        for dependency in dependencies(path):
            if dependency.startswith(("/usr/lib/", "/System/Library/")):
                continue
            if dependency.startswith("@rpath/"):
                resolved = contents / "Frameworks" / dependency[len("@rpath/"):]
            elif dependency.startswith("@loader_path/"):
                resolved = path.parent / dependency[len("@loader_path/"):]
            elif dependency.startswith("@executable_path/"):
                resolved = contents / "MacOS" / dependency[len("@executable_path/"):]
            else:
                raise RuntimeError(f"External dependency in {path}: {dependency}")
            if not resolved.exists() or not resolved.resolve().is_relative_to(contents.resolve()):
                raise RuntimeError(f"Dependency leaves the bundle or is missing: {resolved}")
        for value in rpaths(path):
            if not value.startswith(("@loader_path/", "@executable_path/")):
                raise RuntimeError(f"External runtime search path in {path}: {value}")
    for tool in TOOLS:
        if not os.access(contents / "MacOS" / tool, os.X_OK):
            raise RuntimeError(f"Missing executable: {tool}")
    for resource in ("LinCUPL.icns", "share/lincupl/lincupl.dl", "share/lincupl/help/index.html"):
        if not (contents / "Resources" / resource).is_file():
            raise RuntimeError(f"Missing resource: {resource}")
    run("codesign", "--verify", "--deep", "--strict", app)
    print(f"Verified {len(binaries)} Mach-O files: universal, macOS {info['LSMinimumSystemVersion']}, self-contained")


def bundle(args):
    build, prefix, destination = args.build.resolve(), args.qt.resolve(), args.output.resolve()
    metadata = json.loads((prefix / "lincupl-qt.json").read_text())
    if any(metadata.get(key) != value for key, value in CONFIG.items()):
        raise RuntimeError("Qt prefix does not match cmake/macos-qt.json; rebuild it")
    app = destination / "LinCUPL.app"
    if app.exists():
        raise RuntimeError(f"Output already exists; choose a new output directory: {app}")
    contents = app / "Contents"
    binaries, resources = contents / "MacOS", contents / "Resources"
    frameworks, plugins = contents / "Frameworks", contents / "PlugIns"
    for directory in (binaries, resources, frameworks, plugins):
        directory.mkdir(parents=True, exist_ok=True)
    for name in TOOLS:
        shutil.copy2(build / "bin" / name, binaries / name)
    shutil.copytree(build / "share/lincupl", resources / "share/lincupl")
    shutil.copy2(ROOT / "packaging/macos/LinCUPL.icns", resources)
    shutil.copy2(ROOT / "LICENSE", resources / "LICENSE")
    shutil.copy2(ROOT / "third_party/espresso/COPYRIGHT", resources / "espresso-COPYRIGHT")
    shutil.copytree(prefix / "licenses", resources / "licenses/Qt")
    if not list((resources / "licenses/Qt/source").glob("*.tar.xz")):
        raise RuntimeError("The private Qt prefix is missing its corresponding source archive")
    shutil.copy2(prefix / "lincupl-qt.json", resources / "licenses/Qt/build.json")
    shutil.copy2(ROOT / "doc/macos.md", resources / "MACOS.md")
    # The companion simulator and compiler tools use this same runtime.
    (contents / "Resources/qt.conf").write_text("[Paths]\nPlugins = PlugIns\n")
    for category, names in {"platforms": ("qcocoa", "qoffscreen"),
                            "styles": ("qmacstyle",),
                            "imageformats": ("qgif", "qico", "qjpeg",)}.items():
        for name in names:
            source = prefix / "plugins" / category / f"lib{name}.dylib"
            if not source.is_file():
                raise RuntimeError(f"Missing Qt plugin: {source}")
            target = plugins / category / source.name
            target.parent.mkdir(exist_ok=True)
            shutil.copy2(source, target)
    queue = list(macho_files(contents))
    visited = set()
    while queue:
        path = queue.pop()
        if path in visited:
            continue
        visited.add(path)
        for dependency in dependencies(path):
            if dependency.startswith(("/usr/lib/", "/System/Library/")):
                continue
            if dependency.startswith("@rpath/"):
                relative = Path(dependency[len("@rpath/"):])
            elif dependency.startswith(str(prefix / "lib") + "/"):
                relative = Path(dependency).relative_to(prefix / "lib")
            else:
                raise RuntimeError(f"Unexpected runtime dependency in {path}: {dependency}")
            target = frameworks / relative
            if not target.exists():
                if relative.parts[0].endswith(".framework"):
                    shutil.copytree(prefix / "lib" / relative.parts[0], frameworks / relative.parts[0],
                                    symlinks=True, ignore=shutil.ignore_patterns(
                                        "Headers", "PrivateHeaders", "Modules", "*.prl", "_CodeSignature"))
                    queue.extend(macho_files(frameworks / relative.parts[0]))
                else:
                    shutil.copy2(prefix / "lib" / relative, target)
                    queue.append(target)
            replacement = "@rpath/" + relative.as_posix()
            if dependency != replacement:
                run("install_name_tool", "-change", dependency, replacement, path)
        if path.is_relative_to(frameworks):
            run("install_name_tool", "-id", "@rpath/" + path.relative_to(frameworks).as_posix(), path)
        for value in rpaths(path):
            if value != "@executable_path/../Frameworks":
                run("install_name_tool", "-delete_rpath", value, path)
        if "@executable_path/../Frameworks" not in rpaths(path):
            run("install_name_tool", "-add_rpath", "@executable_path/../Frameworks", path)
    info = {
        "CFBundleName": "LinCUPL", "CFBundleDisplayName": "LinCUPL",
        "CFBundleIdentifier": "org.lincupl.LinCUPL", "CFBundleExecutable": "lincupl",
        "CFBundlePackageType": "APPL", "CFBundleIconFile": "LinCUPL.icns",
        "CFBundleShortVersionString": args.version, "CFBundleVersion": args.version,
        "LSMinimumSystemVersion": CONFIG["deployment_target"],
        "LSApplicationCategoryType": "public.app-category.developer-tools",
        "NSHighResolutionCapable": True,
        "NSHumanReadableCopyright": "Copyright 2026 LinCUPL team",
        "CFBundleDocumentTypes": [{"CFBundleTypeName": "CUPL source",
            "CFBundleTypeRole": "Editor", "LSHandlerRank": "Alternate",
            "CFBundleTypeExtensions": ["pld", "si", "dev", "jed", "abs", "wo"]}],
    }
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    signing = ["--force", "--sign", args.identity]
    if args.identity != "-":
        signing += ["--options", "runtime", "--timestamp"]
    for path in macho_files(contents):
        # Signing the main executable also signs its enclosing bundle, so
        # defer it until all helpers, plugins and frameworks are signed.
        if path != binaries / "lincupl":
            run("codesign", *signing, path)
    for framework in sorted(frameworks.glob("*.framework")):
        run("codesign", *signing, framework)
    run("codesign", *signing, app)
    verify(app)
    print(app)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=ROOT / "build/macos")
    parser.add_argument("--qt", type=Path, default=ROOT / "build/macos-qt/install")
    parser.add_argument("--output", type=Path, default=ROOT / "build/package")
    parser.add_argument("--version", default="1.0.0")
    parser.add_argument("--identity", default=os.environ.get("LINCUPL_CODESIGN_IDENTITY", "-"))
    parser.add_argument("--verify", type=Path)
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("macOS packaging requires macOS")
    if args.verify:
        verify(args.verify.resolve())
    else:
        bundle(args)


if __name__ == "__main__":
    main()
