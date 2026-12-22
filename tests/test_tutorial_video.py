"""The tutorial video is served by the tool itself (launch build, 22 Dec 2026): /tutorial-video sends media/tutorial.mp4
with range requests, so a player can seek without downloading the whole file. The page list links it once the file
is in place and says "Video: to be added" until then; the demo guide explains its availability. The tool's own
pages send no Content-Security-Policy, so nothing blocks the video there; the captured pages' policy still blocks
every media load."""
import re

import pytest

from test_guided_walk import client, REPO  # noqa: F401
import snapshot_safety
import web_annotator as wa

VIDEO = bytes(range(256)) * 40  # 10,240 bytes standing in for the video


@pytest.fixture
def video(tmp_path, monkeypatch):
    path = tmp_path / "media" / "tutorial.mp4"
    path.parent.mkdir()
    path.write_bytes(VIDEO)
    monkeypatch.setattr(wa, "TUTORIAL_VIDEO", path)
    return path


def test_the_tool_serves_the_video_whole_and_in_ranges(client, video):  # noqa: F811
    whole = client.get("/tutorial-video")
    assert whole.status_code == 200 and whole.data == VIDEO
    assert whole.mimetype == "video/mp4"
    assert whole.headers["Accept-Ranges"] == "bytes"
    part = client.get("/tutorial-video", headers={"Range": "bytes=100-199"})
    assert part.status_code == 206 and part.data == VIDEO[100:200]
    assert part.headers["Content-Range"] == f"bytes 100-199/{len(VIDEO)}"
    assert client.get("/tutorial-video", headers={"Range": "bytes=10000-"}).data == VIDEO[10000:]
    assert client.get("/tutorial-video", headers={"Range": "bytes=-40"}).data == VIDEO[-40:]
    assert client.get("/tutorial-video", headers={"Range": f"bytes={len(VIDEO)}-"}).status_code == 416
    assert client.head("/tutorial-video").headers["Content-Length"] == str(len(VIDEO))
    assert "Content-Security-Policy" not in whole.headers


def test_no_video_file_means_no_link_and_a_404(client, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(wa, "TUTORIAL_VIDEO", tmp_path / "media" / "tutorial.mp4")
    assert client.get("/tutorial-video").status_code == 404
    assert '<li id="tutorial-video">Video: to be added</li>' in client.get("/").text


def test_the_page_list_links_the_tools_own_video(client, video):  # noqa: F811
    page = client.get("/")
    assert '<li id="tutorial-video"><a href="/tutorial-video">Video</a>: watch it after the guide.</li>' in page.text
    assert "Content-Security-Policy" not in page.headers  # the tool's own pages: nothing to block the video


def test_captured_pages_still_block_media():
    policy = dict(part.strip().split(" ", 1) for part in snapshot_safety.CSP.split(";") if part.strip())
    assert policy["default-src"] == "'none'" and "media-src" not in policy


def test_the_demo_guide_explains_video_availability(client):
    guide = client.get("/guide").text
    assert "The tutorial video will be re-rendered." in guide
    assert "The home page links it when it is available." in guide
