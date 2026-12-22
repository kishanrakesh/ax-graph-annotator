"""First-pass protection (Kishan, 20 Dec 2026 08:59, from the UI and practice jury; docs/DEVIATIONS.md).

Codex's reproduction (jury checks/optional-review-api.log): after a page's three annotators complete it, one of them
opens the optional review and sees a pair another annotator selected. Leaving the review, they could select that pair
on the study page and complete the page again, and the pair's counted support rose from 1/3 to 2/3, into the paper's
high-agreement subset. Once the review has shown a code its pairs on a page, that code's first pass there is
read-only on every write path. Edits before that point, review answers and withdrawal are unchanged.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import web_annotator as wa
import annotation_store as store
from test_prelaunch import participant
from test_guided_walk import SOURCE, TARGET, walk, review, complete, save_pair, write_page
from test_launch_review import trio, get_review, finish


def support(pair=("source", "target")):
    """How many of the page's counted annotators selected the pair, out of the counted annotators."""
    counted = wa.completed_codes("page1")[:wa.ANNOTATORS_PER_PAGE]
    selecting = {a["annotator"] for a in wa.counted_annotations("page1")
                 if ((a.get("graph_mapping") or {}).get("source_id"),
                     (a.get("graph_mapping") or {}).get("target_id")) == pair}
    return f"{len(selecting)}/{len(counted)}"


def remove_pair(c):
    return c.delete("/api/annotations/page1", json={"annotator": c.code, "source": SOURCE, "target": TARGET})


def test_a_pair_seen_in_the_optional_review_cannot_raise_its_counted_support(participant):
    viewer = participant
    people = trio(viewer)  # people[1] selects the pair; the viewer and people[2] answer None.
    assert support() == "1/3"
    opened = get_review(viewer)
    assert opened.status_code == 200
    shown = next(p for p in opened.json["pairs"] if (p["source_id"], p["target_id"]) == ("source", "target"))
    assert shown["answer"] is None
    # The viewer leaves the review without answering, selects the displayed pair on the study page and completes again.
    attempts = {"save the pair": save_pair(viewer), "answer Targets reviewed": review(viewer, state="targets"),
                "complete the page": complete(viewer)}
    assert support() == "1/3", f"the reviewed pair's counted support rose from 1/3 to {support()}"
    assert {step: r.status_code for step, r in attempts.items()} == dict.fromkeys(attempts, 409)
    assert all(r.json["error"] == wa.FIRST_PASS_LOCKED for r in attempts.values())
    assert set(wa.completed_codes("page1")) == {p.code for p in people}


def test_every_first_pass_write_is_refused_once_the_review_has_shown_its_pairs(participant):
    people = trio(participant)
    selector = people[1]  # Has the pair saved, so a removal would otherwise succeed.
    labels, walks = wa.load_annotations("page1"), wa.load_walks("page1")
    order = wa.completed_codes("page1")
    assert walk(selector).json["first_pass_locked"] is False
    assert get_review(selector).status_code == 200
    assert walk(selector).json["first_pass_locked"] is True
    refused = {
        "save a target": save_pair(selector),
        "remove a target": remove_pair(selector),
        "answer": review(selector, state="unfinished"),
        "move the saved position": review(selector, current_source="later"),
        "complete": complete(selector),
    }
    assert {step: r.status_code for step, r in refused.items()} == dict.fromkeys(refused, 409)
    assert all(r.json == {"error": wa.FIRST_PASS_LOCKED} for r in refused.values())
    assert wa.load_annotations("page1") == labels
    assert wa.load_walks("page1") == walks
    assert wa.completed_codes("page1") == order
    # Only the code that opened the review is locked.
    assert walk(people[2]).json["first_pass_locked"] is False
    assert review(people[2], state="unfinished").status_code == 200


def test_edits_before_the_review_opens_review_answers_and_withdrawal_stay_open(participant):
    viewer = participant
    people = trio(viewer)
    before = walk(viewer).json
    assert before["review_available"] is True and before["first_pass_locked"] is False
    assert before["review_notice"] == wa.REVIEW_NOTICE
    # The review is open to the viewer but not opened: an ordinary edit still saves, and completing again restores it.
    assert review(viewer, state="unfinished").status_code == 200
    assert walk(viewer).json["review_available"] is False
    finish(viewer)
    opened = get_review(viewer)
    assert opened.status_code == 200
    after = walk(viewer).json
    assert after["first_pass_locked"] is True and after["review_notice"] is None
    assert after["review_available"] is True  # The way back into the review stays.
    answer = viewer.post("/api/optional-review/page1", json={
        "code": viewer.code, "pair_index": 0, "answer": "no",
        "graph_sha256": opened.json["graph_sha256"], "snapshot_sha256": opened.json["snapshot_sha256"]})
    assert answer.status_code == 200
    assert get_review(viewer).json["pairs"][0]["answer"] == "no"
    assert viewer.post("/api/withdraw", json={"code": viewer.code, "confirm": True}).status_code == 200
    with store.transaction(wa.DATA_DIR) as db:
        for table in ("optional_review_draws", "optional_review_answers", "completions"):
            assert not db.execute(f"SELECT * FROM {table} WHERE code = ?", (viewer.code,)).fetchall()
    assert all(a["annotator"] != viewer.code for a in wa.load_annotations("page1"))
    assert {p.code for p in people[1:]} <= set(wa.completed_codes("page1"))


def test_the_shell_explains_the_lock_before_the_review_link(participant):
    shell = participant.get("/annotate/page1").text
    assert 'id="review-notice"' in shell and 'id="optional-review-link"' in shell
    assert shell.index('id="review-notice"') < shell.index('id="optional-review-link"')
    script = participant.get("/static/guided_walk.js").text
    assert "first_pass_locked" in script and "review_notice" in script


def test_a_draw_without_pairs_or_from_an_older_capture_does_not_lock(participant):
    people = trio(participant)
    assert get_review(participant).status_code == 200
    with store.transaction(wa.DATA_DIR) as db:
        saved = json.loads(db.execute("SELECT record FROM optional_review_draws WHERE code = ?",
                                      (participant.code,)).fetchone()[0])
        db.execute("UPDATE optional_review_draws SET record = ? WHERE code = ?",
                   (json.dumps({**saved, "pairs": []}), participant.code))
    assert wa.first_pass_locked("page1", participant.code) is False
    with store.transaction(wa.DATA_DIR) as db:
        db.execute("UPDATE optional_review_draws SET record = ? WHERE code = ?",
                   (json.dumps(saved), participant.code))
    assert wa.first_pass_locked("page1", participant.code) is True
    # A recapture invalidates the old first pass and its draw together: a new first pass is open.
    path = wa.DATA_DIR / "page1/snapshot.html"
    path.write_text(path.read_text() + "\n")
    assert wa.first_pass_locked("page1", participant.code) is False
    assert save_pair(participant).status_code == 201
    write_page(wa.DATA_DIR / "practice_1")
    assert wa.first_pass_locked("practice_1", participant.code) is False
