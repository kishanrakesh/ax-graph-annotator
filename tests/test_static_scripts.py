"""The real server must serve the page scripts; the client fixture patches APP_DIR, so it can't catch this."""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "app"))
import web_annotator as wa

SCRIPTS = ("annotator.js", "guided_walk.js", "snapshot_layout.js", "annotation_api.js")


def test_page_scripts_served_with_unpatched_app_dir():
    client = wa.app.test_client()
    for name in SCRIPTS:
        response = client.get(f"/static/{name}")
        assert response.status_code == 200, f"/static/{name} returned {response.status_code}"
        assert response.data == (REPO / "app" / name).read_bytes()
