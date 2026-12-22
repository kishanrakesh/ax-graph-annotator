"""Walk cap (Kishan, 17 Dec 2026): a page with more than 50 walk sources shows a fixed random 50.

Every test below fails when the cap is removed (guided_walk.capped returning its input):
evidence in PROGRESS-launch.md, "Walk cap, 17 Dec".
"""
from consent_helpers import issue
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "app"))
sys.path.insert(0, str(REPO / "scripts"))
import web_annotator as wa
import guided_walk
from test_guided_walk import write_page

SIZES = {"page_big": 120, "page_51": 51, "page_50": 50}
ALL_BIG = [f"w{i:03d}" for i in range(120)]
# The 50 that page_big shows, fixed by the study seed (42) and the page id alone. A change here
# changes what volunteers see on every capped page, so it needs a deviation-log entry first.
GOLDEN_BIG = [f"w{i:03d}" for i in (
    0, 1, 2, 3, 8, 12, 18, 19, 20, 21, 22, 24, 29, 32, 33, 34, 36, 37, 39, 41, 42, 46, 48, 52, 54,
    56, 58, 61, 63, 67, 70, 78, 80, 82, 83, 84, 85, 86, 87, 96, 101, 103, 104, 112, 113, 114, 115,
    117, 118, 119)]


def write_walk_page(folder, n):
    """n named, visible widgets on a 10-wide grid, so page order is index order; the file lists
    them in reverse, among nodes the walk always skips (hidden, no XPath, no size, not a widget)."""
    folder.mkdir(parents=True, exist_ok=True)
    roles = {"button": 1, "link": 2, "statictext": 3}

    def node(nid, role, xpath, y, x, visible=1, w=.05):
        return {"id": nid, "role_id": roles[role], "text": f"Label {nid}", "xpath": xpath,
                "bin": {"is_visible": visible}, "num": {"x_norm": x, "y_norm": y, "w_norm": w, "h_norm": .01}}
    widgets = [node(f"w{i:03d}", "button" if i % 2 else "link", f"/html[1]/body[1]/div[{i + 1}]/b[1]",
                    .01 + (i // 10) * .02, (i % 10) / 10) for i in range(n)]
    skipped = [node("hidden", "button", "/html[1]/body[1]/i[1]", 0, 0, visible=0),
               node("no_xpath", "button", "", 0, 0),
               node("no_size", "link", "/html[1]/body[1]/i[2]", 0, 0, w=0),
               node("label", "statictext", "/html[1]/body[1]/p[1]", 0, 0)]
    (folder / "page.graph.json").write_text(json.dumps(
        {"vocabs": {"role": roles}, "nodes": skipped[:2] + widgets[::-1] + skipped[2:], "edges": []}))
    (folder / "snapshot.html").write_text(
        "<html><body>" + "".join(f"<div><b>{i}</b></div>" for i in range(n)) + "<p>Label</p></body></html>")


@pytest.fixture
def client(tmp_path, monkeypatch):
    data = tmp_path / "data"
    for name, n in SIZES.items():
        write_walk_page(data / name, n)
    write_page(data / "page1")  # test_guided_walk's two-source page
    monkeypatch.setattr(wa, "DATA_DIR", data)
    monkeypatch.setattr(wa, "APP_DIR", REPO / "app")
    monkeypatch.setattr(wa, "_GRAPH_INDEX_CACHE", {})
    monkeypatch.setattr(wa, "_SNAPSHOT_SHA_CACHE", {})
    c = wa.app.test_client()
    c.code = issue(c).get_json()["code"]
    return c


def ids(sources):
    return [s["node_id"] for s in sources]


def every_source(page):
    graph = json.loads((wa.DATA_DIR / page / "page.graph.json").read_text())
    return guided_walk.sources(graph, wa.widget_roles())


def walk(c, page):
    return c.get(f"/api/walk/{page}?code={c.code}")


def fingerprint(body):
    return {k: body[k] for k in ("graph_sha256", "snapshot_sha256")}


def answer(c, page, source_id, state, hashes):
    return c.post(f"/api/walk/{page}", json={"code": c.code, "source_id": source_id, "state": state, **hashes})


def complete(c, page, hashes):
    return c.post(f"/api/walk/{page}/complete", json={"code": c.code, **hashes})


def finish(c, page):
    """Answer every source the walk lists, as a volunteer would, then complete the page."""
    body = walk(c, page).json
    for source in body["sources"]:
        assert answer(c, page, source["node_id"], "none", fingerprint(body)).status_code == 200
    assert complete(c, page, fingerprint(body)).status_code == 200


def test_pages_with_50_or_fewer_sources_are_unchanged_and_the_cap_starts_above_50(client):
    for page, n in (("page1", 2), ("page_50", 50)):
        full = every_source(page)
        assert len(full) == n
        assert wa.walk_sources(page) == full  # the same sources, order and fields
        body = walk(client, page).json
        assert ids(body["sources"]) == ids(full) and body["total"] == n
    # One more source and the cap applies: the line is "more than 50".
    assert len(wa.walk_sources("page_51")) == 50


def test_a_page_over_50_shows_exactly_50_of_its_own_sources_in_page_order(client):
    full = ids(every_source("page_big"))
    assert full == ALL_BIG  # top to bottom, then left to right; skipped nodes stay out
    body = walk(client, "page_big").json
    shown = ids(body["sources"])
    assert len(shown) == body["total"] == guided_walk.WALK_CAP == 50
    assert len(set(shown)) == 50 and set(shown) <= set(full)
    assert shown == [n for n in full if n in set(shown)]  # in page order
    assert shown != full[:50]  # a random 50, not the top of the page
    edge = ids(wa.walk_sources("page_51"))
    assert len(edge) == 50 and edge == [n for n in ids(every_source("page_51")) if n in set(edge)]


SAME_PAGE_ELSEWHERE = (
    "import json, sys\n"
    "from pathlib import Path\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "import web_annotator as wa\n"
    "wa.DATA_DIR = Path(sys.argv[2])\n"
    "print(json.dumps([s['node_id'] for s in wa.walk_sources('page_big')]))\n")


def test_the_same_50_for_two_volunteers_and_in_two_separate_processes(client, tmp_path):
    first = ids(walk(client, "page_big").json["sources"])
    client.code = issue(client).json["code"]
    second = ids(walk(client, "page_big").json["sources"])
    assert first == second == GOLDEN_BIG
    env = {k: v for k, v in os.environ.items() if k not in {"DATABASE_URL", "DYNO"}}
    runs = [subprocess.run([sys.executable, "-c", SAME_PAGE_ELSEWHERE, str(REPO / "app"), str(wa.DATA_DIR)],
                           env={**env, "PYTHONHASHSEED": hash_seed}, cwd=tmp_path,
                           capture_output=True, text=True, timeout=120)
            for hash_seed in ("1", "2")]  # different str hashes: the draw must not use hash()
    assert [run.returncode for run in runs] == [0, 0], [run.stderr for run in runs]
    assert [json.loads(run.stdout) for run in runs] == [GOLDEN_BIG, GOLDEN_BIG]


def test_a_page_counts_as_reviewed_after_its_50_are_reviewed_and_not_before(client):
    body = walk(client, "page_big").json
    hashes, listed = fingerprint(body), ids(body["sources"])
    for node_id in listed[:49]:
        assert answer(client, "page_big", node_id, "none", hashes).status_code == 200
    assert complete(client, "page_big", hashes).status_code == 422  # one of its 50 is still open
    assert answer(client, "page_big", listed[49], "unsure", hashes).status_code == 200
    done = complete(client, "page_big", hashes)
    assert done.status_code == 200 and done.json["completed"] and done.json["counted"]
    progress = walk(client, "page_big").json
    assert progress["reviewed"] == progress["total"] == 50 and progress["completed"]
    assert wa.completed_codes("page_big") == [client.code]
    assert client.get("/api/coverage/page_big").json["n_completions"] == 1
    # A source outside the page's 50 cannot be answered, so it never holds a page open.
    outside = next(n for n in ALL_BIG if n not in set(GOLDEN_BIG))
    assert answer(client, "page_big", outside, "none", hashes).status_code == 422
    assert wa.completed_codes("page_big") == [client.code]


def test_both_exports_and_the_optional_review_use_the_same_50(client, tmp_path):
    codes = []
    for _ in range(3):
        client.code = issue(client).json["code"]
        codes.append(client.code)
        finish(client, "page_big")
    expected = set(GOLDEN_BIG)
    from export_public_annotations import export as export_public
    records = [r for r in export_public(wa.DATA_DIR, tmp_path / "public.json") if r["page"] == "page_big"]
    assert len(records) == 3
    for record in records:
        answered = [a["source_id"] for a in record["answers"]]
        assert len(answered) == 50 and set(answered) == expected
    from export_annotations import export as export_team
    assert export_team(wa.DATA_DIR, tmp_path / "team", ["page_big"]) == ["page_big"]
    reviews = json.loads((tmp_path / "team" / "page_big" / "reviews.json").read_text())
    assert set(reviews) == set(codes)
    assert all(set(review["states"]) == expected for review in reviews.values())
    client.code = codes[0]  # the optional review draws its pairs' sources from the same list
    pairs = client.get(f"/api/optional-review/page_big?code={client.code}").json["pairs"]
    assert len(pairs) == 30 and {pair["source_id"] for pair in pairs} <= expected


def test_the_selection_record_holds_each_pages_count_and_shown_sources(client, tmp_path, capsys):
    import walk_cap_selection
    write_walk_page(wa.DATA_DIR / "practice_demo", 60)  # practice pages are not study data
    out = tmp_path / "selection.json"
    walk_cap_selection.main(["--data", str(wa.DATA_DIR), "--output", str(out)])
    record = json.loads(out.read_text())
    assert (record["cap"], record["seed"]) == (50, 42)
    assert set(record["pages"]) == {"page1", "page_50", "page_51", "page_big"}
    for page, entry in record["pages"].items():
        assert entry["node_ids"] == ids(wa.walk_sources(page))
        assert entry["graph_sha256"] == wa.fingerprints(page)["graph_sha256"]
        assert entry["walk_sources"] == len(every_source(page)) == SIZES.get(page, 2)
    assert record["pages"]["page_big"]["node_ids"] == GOLDEN_BIG
    assert [record["pages"][p]["shown"] for p in ("page1", "page_50", "page_51", "page_big")] == [2, 50, 50, 50]
    assert "page_big\t120 -> 50" in capsys.readouterr().out
    written = out.read_bytes()
    walk_cap_selection.main(["--data", str(wa.DATA_DIR), "--output", str(out)])
    assert out.read_bytes() == written  # no timestamp: an unchanged selection is an unchanged file


def test_the_selection_record_holds_each_pages_chance_of_being_drawn(client, tmp_path):
    # The approved application (Procedures): "The tool saves which elements were drawn and each element's chance of
    # being drawn". The draw is uniform, so every walk source on a page has the page's chance (Kishan, 19 Dec 2026).
    import walk_cap_selection
    out = tmp_path / "selection.json"
    walk_cap_selection.main(["--data", str(wa.DATA_DIR), "--output", str(out)])
    record = json.loads(out.read_text())
    capped, uncapped = record["pages"]["page_big"], record["pages"]["page1"]
    assert (capped["walk_sources"], capped["shown"], uncapped["walk_sources"], uncapped["shown"]) == (120, 50, 2, 2)
    assert capped["chance"] == capped["shown"] / capped["walk_sources"] == 50 / 120
    assert uncapped["chance"] == uncapped["shown"] / uncapped["walk_sources"] == 1.0
    assert all(page["chance"] == page["shown"] / page["walk_sources"] for page in record["pages"].values())
    assert "uniform" in record["chance_rule"] and "every walk source on a page" in record["chance_rule"]
