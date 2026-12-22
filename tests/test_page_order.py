"""Need-first page order (Kishan, 22 Dec 2026 11:07; docs/DEVIATIONS.md). The page list shows the practice pages
first; then the pages this code has started and not completed; then the rest, the pages the fewest people have
worked on first ("worked on" as availability counts it: a saved answer or a saved target, completed walks
included). Ties come in an order fixed for each code and different between codes. No count is ever sent or shown,
and which pages are listed is unchanged. Before this, study pages came in alphabetical order for everyone."""
import json
import os
import subprocess
import sys

from consent_helpers import issue
from test_guided_walk import client, write_page, SOURCE, TARGET, REPO  # noqa: F401
import annotation_store as store
import web_annotator as wa

LISTING_KEYS = {"id", "name", "path", "url", "timestamp", "my_annotation_count", "has_graph", "practice"}


def add_pages(*names):
    for name in names:
        write_page(wa.DATA_DIR / name)


def order(c, code):
    return [s["id"] for s in c.get(f"/api/snapshots?code={code}").json]


def study(c, code):
    return [page for page in order(c, code) if not page.startswith("practice_")]


def answer(c, page, code, source="source", state="none"):
    body = c.get(f"/api/walk/{page}?code={code}").json
    response = c.post(f"/api/walk/{page}", json={"code": code, "source_id": source, "state": state,
                                                  "graph_sha256": body["graph_sha256"],
                                                  "snapshot_sha256": body["snapshot_sha256"]})
    assert response.status_code == 200, response.json
    return response


def save_target(c, page, code):
    assert c.post(f"/api/annotations/{page}", json={"annotator": code, "source": SOURCE,
                                                    "target": TARGET}).status_code == 201


def complete(c, page, code):
    answer(c, page, code, "source", "none")
    answer(c, page, code, "later", "unsure")
    body = c.get(f"/api/walk/{page}?code={code}").json
    assert c.post(f"/api/walk/{page}/complete", json={"code": code, "graph_sha256": body["graph_sha256"],
                  "snapshot_sha256": body["snapshot_sha256"]}).status_code == 200


def known_codes(*codes):
    """Codes with fixed letters, so the tie order is the same on every run of this test."""
    with store.transaction(wa.DATA_DIR) as db:
        for code in codes:
            db.execute("INSERT INTO codes VALUES (?, ?) ON CONFLICT(code) DO NOTHING", (code, "{}"))
    return codes


def test_practice_first_then_the_pages_fewest_people_have_worked_on(client):
    add_pages("page2", "page3", "page4", "practice_2", "practice_10", "practice_1")
    for _ in range(2):  # page1: two people with saved answers
        answer(client, "page1", issue(client).json["code"])
    save_target(client, "page2", issue(client).json["code"])  # page2: one person with a saved target only
    complete(client, "page3", issue(client).json["code"])  # page3: one person with a completed walk
    newcomer = issue(client).json["code"]  # page4: nobody yet
    listed = order(client, newcomer)
    assert listed[:3] == ["practice_1", "practice_2", "practice_10"]
    assert listed[3] == "page4"
    assert set(listed[4:6]) == {"page2", "page3"}
    assert listed[6] == "page1"
    # A page an opened walk only looked at (a saved position, no answer and no target) is not worked on.
    assert client.post("/api/walk/page4", json={"code": issue(client).json["code"], "current_source": "later",
                       **{k: v for k, v in client.get(f"/api/walk/page4?code={newcomer}").json.items()
                          if k.endswith("sha256")}}).status_code == 200
    assert order(client, newcomer)[3] == "page4"


def test_ties_come_in_an_order_fixed_for_each_code_and_different_between_codes(client):
    pages = [f"page{n}" for n in range(2, 9)]
    add_pages(*pages)
    first, second = known_codes("AAAA-AAAA", "BBBB-BBBB")
    assert study(client, first) == study(client, first), "the same order on every load"
    assert sorted(study(client, first)) == sorted(study(client, second))
    assert study(client, first) != study(client, second), "codes see different orders among tied pages"
    # Not Python's hash(), which changes between processes: two fresh processes give the same order.
    script = ("import sys, json; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
              "import web_annotator as wa; wa.DATA_DIR = Path(sys.argv[2]); "
              "print(json.dumps([s['id'] for s in wa.app.test_client().get('/api/snapshots?code=' + sys.argv[3]).json]))")
    runs = [subprocess.run([sys.executable, "-c", script, str(REPO / "app"), str(wa.DATA_DIR), first],
                           env={**os.environ, "PYTHONHASHSEED": seed}, capture_output=True, text=True,
                           check=True).stdout for seed in ("1", "2")]
    assert json.loads(runs[0]) == json.loads(runs[1]) == order(client, first)


def test_a_page_this_code_started_and_has_not_completed_comes_first(client):
    add_pages("page2", "page3")
    me = issue(client).json["code"]
    others = [issue(client).json["code"] for _ in range(2)]
    for code in others:
        answer(client, "page3", code)  # page3 has the most people (and comes last alphabetically)
    answer(client, "page3", me)
    assert study(client, me)[0] == "page3", "my unfinished page, though it has the most people"
    assert study(client, others[0])[0] == "page3", "theirs too"
    assert study(client, issue(client).json["code"])[-1] == "page3", "last for someone who hasn't started it"
    complete(client, "page3", me)
    assert study(client, me)[-1] == "page3", "completed: back among the rest, by how many have worked on it"


def test_no_count_is_sent_and_the_page_list_suggests_the_top(client):
    add_pages("page2")
    answer(client, "page1", issue(client).json["code"])
    me = issue(client).json["code"]
    for card in client.get(f"/api/snapshots?code={me}").json:
        assert set(card) == LISTING_KEYS, "nothing about other people's work in the listing"
    page = client.get("/").text
    assert "After the tutorial, choose any page below. You may do one page or several" in page
    assert "any order" not in page
    assert "We suggest starting at the top of the list." in page
