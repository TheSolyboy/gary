#!/usr/bin/env python3
"""Build the iPhone app's Memory picture: apps/ios/Gary/Resources/memory-stage.html.

The page is the desktop's own 3D engine (apps/desktop/src/components/memory3d/stage.ts with
lib/graph.ts, graph3d.ts and clusters.ts), bundled by rolldown from apps/ios/memory-stage/page.ts
and inlined into page.html. The output records a hash of every source it was made from, so
``--check`` (and tests/test_memory_stage.py) can tell when the committed file is stale without
running node.

    apps/ios/scripts/build-memory-stage.sh          rebuild (needs apps/desktop/node_modules)
    python3 apps/ios/scripts/memory_stage.py --check
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
HERE = REPO / "apps/ios/memory-stage"
DESKTOP = REPO / "apps/desktop"
OUT = REPO / "apps/ios/Gary/Resources/memory-stage.html"
ROLLDOWN = DESKTOP / "node_modules/.bin/rolldown"
# Always part of the hash, whatever rolldown reports.
FIXED = [
    "apps/ios/memory-stage/page.html",
    "apps/ios/memory-stage/rolldown.config.mjs",
    "apps/ios/scripts/memory_stage.py",
]
MARK = re.compile(r"<!--SOURCES (\{.*?\}) -->", re.S)


def _package_of(path: str) -> str | None:
    """'node_modules/three/build/x.js' -> 'three' (scoped names keep their scope)."""
    parts = path.split("node_modules/")[-1].split("/")
    if not parts or not parts[0]:
        return None
    return "/".join(parts[:2]) if parts[0].startswith("@") else parts[0]


def _version(package: str) -> str:
    manifest = DESKTOP / "node_modules" / package / "package.json"
    return json.loads(manifest.read_text())["version"]


def sources_of(module_ids: list[str]) -> tuple[list[str], dict[str, str]]:
    """Repo files and npm packages (name -> version) a bundle was made from."""
    files: set[str] = set(FIXED)
    packages: dict[str, str] = {}
    for raw in module_ids:
        path = raw.split("?")[0].lstrip("\0")
        if "node_modules/" in path:
            package = _package_of(path)
            if package:
                packages[package] = _version(package)
            continue
        try:
            files.add(Path(path).resolve().relative_to(REPO).as_posix())
        except ValueError:
            continue  # a virtual module (rolldown's runtime)
    return sorted(files), dict(sorted(packages.items()))


def digest(files: list[str], packages: dict[str, str]) -> str:
    h = hashlib.sha256()
    for name in files:
        h.update(name.encode() + b"\0" + (REPO / name).read_bytes() + b"\0")
    for name, version in packages.items():
        h.update(f"{name}@{version}\0".encode())
    return h.hexdigest()


def build() -> None:
    if not ROLLDOWN.exists():
        sys.exit(f"{ROLLDOWN} is missing: run npm ci in apps/desktop first")
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "stage.js"
        modules = Path(tmp) / "modules.json"
        env = {**os.environ, "MEMORY_STAGE_OUT": str(script), "MEMORY_STAGE_MODULES": str(modules)}
        subprocess.run(
            [str(ROLLDOWN), "-c", str(HERE / "rolldown.config.mjs")],
            cwd=DESKTOP,
            env=env,
            check=True,
        )
        bundle = script.read_text()
        files, packages = sources_of(json.loads(modules.read_text()))
    # a "</script" inside the bundle would end the inline script early
    bundle = bundle.replace("</script", "<\\/script")
    record = {"sha256": digest(files, packages), "files": files, "packages": packages}
    template = (HERE / "page.html").read_text()
    page = template.replace("<!--SOURCES-->", f"<!--SOURCES {json.dumps(record)} -->")
    page = page.replace("/*BUNDLE*/", bundle)
    OUT.write_text(page)
    print(f"wrote {OUT.relative_to(REPO)} ({len(page) // 1024} KB, {len(files)} sources)")


def problems() -> list[str]:
    """Why the committed memory-stage.html is out of date, or [] when it is current."""
    if not OUT.exists():
        return [f"{OUT.relative_to(REPO)} is missing"]
    found = MARK.search(OUT.read_text())
    if not found:
        return [f"{OUT.relative_to(REPO)} has no SOURCES record"]
    record = json.loads(found.group(1))
    missing = [name for name in record["files"] if not (REPO / name).exists()]
    if missing:
        return [f"source gone: {name}" for name in missing]
    out: list[str] = []
    if digest(record["files"], record["packages"]) != record["sha256"]:
        out.append("a source of the memory stage changed since memory-stage.html was built")
    if (DESKTOP / "node_modules").exists():
        for name, version in record["packages"].items():
            if (DESKTOP / "node_modules" / name).exists() and _version(name) != version:
                out.append(f"{name} is {_version(name)} now, the page was built with {version}")
    return out


if __name__ == "__main__":
    if "--check" in sys.argv:
        found = problems()
        for line in found:
            print(line, file=sys.stderr)
        if found:
            sys.exit("memory-stage.html is stale: run apps/ios/scripts/build-memory-stage.sh")
        print("memory-stage.html is current")
    else:
        build()
