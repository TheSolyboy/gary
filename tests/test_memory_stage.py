"""The iPhone app's Memory picture is the desktop's own 3D Stage, bundled into
apps/ios/Gary/Resources/memory-stage.html. Fail when that committed file is older than any source
it was built from (stage.ts, graph.ts, graph3d.ts, clusters.ts, api.ts, page.ts, three's version, ...),
the same way the mascot exports are guarded. Rebuild with apps/ios/scripts/build-memory-stage.sh.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _module():
    spec = importlib.util.spec_from_file_location(
        "memory_stage", REPO / "apps/ios/scripts/memory_stage.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_memory_stage_html_is_current():
    assert _module().problems() == []


def test_memory_stage_is_built_from_the_desktop_engine():
    stage = _module()
    record = json.loads(stage.MARK.search(stage.OUT.read_text()).group(1))
    for source in (
        "apps/desktop/src/components/memory3d/stage.ts",
        "apps/desktop/src/lib/graph.ts",
        "apps/desktop/src/lib/graph3d.ts",
        "apps/desktop/src/lib/clusters.ts",
    ):
        assert source in record["files"]
    assert "three" in record["packages"]


def test_a_changed_source_makes_it_stale(tmp_path, monkeypatch):
    stage = _module()
    record = json.loads(stage.MARK.search(stage.OUT.read_text()).group(1))
    # a copy of the repo's sources with one byte of the engine changed
    for name in record["files"]:
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((REPO / name).read_bytes())
    engine = tmp_path / "apps/desktop/src/components/memory3d/stage.ts"
    engine.write_text(engine.read_text() + "\n// changed\n")
    out = tmp_path / "apps/ios/Gary/Resources/memory-stage.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(stage.OUT.read_text())
    monkeypatch.setattr(stage, "REPO", tmp_path)
    monkeypatch.setattr(stage, "OUT", out)
    monkeypatch.setattr(stage, "DESKTOP", tmp_path / "apps/desktop")
    assert stage.problems() != []
