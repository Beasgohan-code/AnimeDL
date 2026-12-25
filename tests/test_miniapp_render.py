"""Mini App front end: render checks (jsdom) and a build-drift check.

Skipped when Node or the frontend's node_modules is not installed, so the
Python suite still runs on a machine without Node. MOCK: the network is stubbed
inside the jsdom test; no Telegram, no provider.
"""

import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
FRONT = ROOT / "frontend" / "miniapp"

node = shutil.which("node")
needs_node = pytest.mark.skipif(
    not (node and (FRONT / "node_modules" / "jsdom").is_dir()),
    reason="Node or frontend/miniapp node_modules not installed",
)


@needs_node
def test_render_checks_pass():
    proc = subprocess.run(
        [node, "--test", "test/render.test.mjs"],
        cwd=FRONT, capture_output=True, text=True, timeout=180,
    )
    assert proc.returncode == 0, proc.stdout[-3000:] + proc.stderr[-1000:]


@needs_node
def test_committed_bundle_matches_source(tmp_path):
    tsc = FRONT / "node_modules" / ".bin" / "tsc"
    if not tsc.exists():
        pytest.skip("typescript not installed")
    proc = subprocess.run(
        [str(tsc), "-p", "tsconfig.json", "--outFile", str(tmp_path / "app.js")],
        cwd=FRONT, capture_output=True, text=True, timeout=180,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    built = tmp_path / "app.js"
    committed = (ROOT / "public" / "miniapp" / "app.js").read_text(encoding="utf8")
    assert built.read_text(encoding="utf8") == committed, "run `npm run build` in frontend/miniapp"
