"""A repeated identical answer must not un-complete a page (launch build, 22 Dec 2026; Codex's answer-buttons audit,
22 Dec, section 5). Every answer POST used to drop the page's completion, so clicking the answer an element already
had took a finished page back and could change which three walks count. An unchanged answer is now a no-op that
returns success; a changed answer still takes the completion back, as before."""
from consent_helpers import issue
from test_guided_walk import client, complete, review, save_pair, walk  # noqa: F401  (client is a fixture)
import web_annotator as wa


def completion(code):
    with wa.database() as db:
        row = db.execute("SELECT sequence FROM completions WHERE snapshot = 'page1' AND code = ?", (code,)).fetchone()
    return row and row[0], wa.load_walks("page1")[code].get("completed_at")


def test_repeating_the_same_answer_keeps_the_page_completed(client):
    assert review(client, "source", "none").status_code == 200
    assert review(client, "later", "unsure").status_code == 200
    assert complete(client).status_code == 200
    before = completion(client.code)
    assert before[0] and before[1]
    again = review(client, "source", "none")
    assert again.status_code == 200 and again.json["success"] is True
    assert review(client, "later", "unsure").status_code == 200
    assert walk(client).json["completed"] and walk(client).json["counted"]
    assert completion(client.code) == before  # Same completion row and time: nothing was rewritten.


def test_repeating_targets_reviewed_keeps_the_page_completed(client):
    assert save_pair(client).status_code == 201
    assert review(client, "source", "targets").status_code == 200
    assert review(client, "later", "none").status_code == 200
    assert complete(client).status_code == 200
    before = completion(client.code)
    assert review(client, "source", "targets").status_code == 200
    assert walk(client).json["completed"] and completion(client.code) == before


def test_repeating_the_same_answer_cannot_change_who_counts(client):
    # Codex's reproduction: four volunteers complete; the first clicks its own None again before the review lock.
    codes = []
    for _ in range(4):
        client.code = issue(client).json["code"]
        codes.append(client.code)
        assert review(client, "source", "none").status_code == 200
        assert review(client, "later", "none").status_code == 200
    for code in codes:
        client.code = code
        assert complete(client).status_code == 200
    assert wa.completed_codes("page1")[:3] == codes[:3]
    client.code = codes[0]
    assert review(client, "source", "none").status_code == 200
    assert wa.completed_codes("page1")[:3] == codes[:3]
    assert {a for a in codes if walk_as(client, a)["counted"]} == set(codes[:3])


def test_a_changed_answer_still_takes_the_completion_back(client):
    assert review(client, "source", "none").status_code == 200
    assert review(client, "later", "none").status_code == 200
    assert complete(client).status_code == 200
    assert review(client, "source", "unsure").status_code == 200
    assert not walk(client).json["completed"]
    assert completion(client.code) == (None, None)
    assert complete(client).status_code == 200  # Completing again counts it again.


def test_an_unchanged_answer_is_still_checked(client):
    # The no-op never bypasses the rules: an answer that doesn't fit the saved parts is refused as before.
    assert review(client, "source", "none").status_code == 200
    assert review(client, "source", "targets").status_code == 422
    assert review(client, "source", "none", graph_sha256="old").status_code == 409


def walk_as(c, code):
    return c.get(f"/api/walk/page1?code={code}").json
