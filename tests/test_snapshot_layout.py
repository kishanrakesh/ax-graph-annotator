from pathlib import Path
import subprocess

import playwright

from test_guided_walk import client

REPO = Path(__file__).resolve().parents[1]
NODE = Path(playwright.__file__).parent / "driver" / "node"


def test_c15_fixed_viewport_scaling_without_reflow(client):
    shell = client.get("/annotate/page1").text
    assert 'width="1366" height="900"' in shell
    response = client.get("/static/snapshot_layout.js")
    assert response.status_code == 200
    result = subprocess.run([str(NODE), str(REPO / "tests/js/layout_checks.cjs"),
                             str(REPO / "app/snapshot_layout.js")], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_c15_source_highlight_tracks_scrolled_geometry():
    result = subprocess.run([str(NODE), str(REPO / "tests/js/annotation_failures.cjs"),
                             str(REPO / "app/annotator.js"), "geometry"], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
