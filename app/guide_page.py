"""Render the local practice guide as a page."""
import html
import re
from pathlib import Path

GUIDE_DIR = Path(__file__).resolve().parent / "guide"
GUIDE_TEXT = GUIDE_DIR / "guide.txt"
EXAMPLES_DIR = GUIDE_DIR / "examples"

ANSWERS = {
    "q1_browser_line": "yes",      # Q1: keep "The tool has been tested with the browser engine that Google Chrome uses ..."
    "q2_examples_1_and_4": "yes",  # Q2: keep Example 1's "Source:" and Example 4 (the "None" example)
}

_EXAMPLE_4 = (
    'EXAMPLE 4. A LINK CALLED "Contact Wikipedia": THE ANSWER IS "None"\n'
    "Picture: examples/example4-wikipedia-contact-none.png\n\n"
    "The page: the bottom of Wikipedia's front page, a row of links such as \"About Wikipedia\", \"Disclaimers\", "
    "\"Contact Wikipedia\" and \"Code of Conduct\".\n\n"
    'The element: the link "Contact Wikipedia".\n\n'
    'What to click: nothing. Choose "None".\n\n'
    "Why: the link's own words already say what it does and whose contact page it opens. Nothing else on the page "
    "changes or adds to its meaning. The links beside it are separate links, not explanations of this one.\n\n")

# (old, new) replacements applied to the text for a "no"; each `old` must occur exactly once.
NO_EDITS = {
    "q1_browser_line": [
        ("The tool has been tested with the browser engine that Google Chrome uses (Microsoft Edge uses it too). ", ""),
    ],
    "q2_examples_1_and_4": [
        # Example 1 keeps only the part the pilot saved (the title), with a picture marking only the title.
        ("Picture: examples/example1-google-wikipedia-link.png",
         "Picture: examples/example1-google-wikipedia-link-title-only.png"),
        ('What to click: the text "Source:", and the box\'s title', "What to click: the box's title"),
        ('"Source:" tells you that the description above comes from Wikipedia. ', ""),
        (" Two parts help, so you click both.", ""),
        # Example 4 goes, with the guide's references to it.
        (_EXAMPLE_4, ""),
        ("Part 2 walks through four examples.", "Part 2 walks through three examples."),
        ("PART 2. FOUR WORKED EXAMPLES", "PART 2. THREE WORKED EXAMPLES"),
        ("Its own words already say everything, as in Example 4 below.", "Its own words already say everything."),
        ("Here those parts were a title, a heading and a short piece of text, and once nothing at all.",
         "Here those parts were a title and a heading."),
    ],
}


def guide_text(answers=None):
    """guide.txt with every "no" answer's edits applied (none by default)."""
    answers = ANSWERS if answers is None else answers
    text = GUIDE_TEXT.read_text(encoding="utf-8")
    for question, answer in answers.items():
        if answer not in ("yes", "no"):
            raise ValueError(f"{question}: answer must be 'yes' or 'no'")
        if answer == "no":
            for old, new in NO_EDITS[question]:
                if text.count(old) != 1:
                    raise ValueError(f"{question}: the guide text changed; this edit no longer applies: {old[:60]!r}")
                text = text.replace(old, new)
    return text


_PICTURE = re.compile(r"^Picture: examples/([A-Za-z0-9_.-]+\.png)$")
_NUMBERED = re.compile(r"^(\d+)\. (.*)$")
_RULE = re.compile(r"^=+$")
_LINK = re.compile(r"https://[^\s<]+|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _inline(line):
    """Escape a line and make its web and email addresses clickable; the visible text is unchanged."""
    out, last = [], 0
    for match in _LINK.finditer(line):
        out.append(html.escape(line[last:match.start()], quote=False))
        address = match.group(0)
        href = address if address.startswith("https://") else f"mailto:{address}"
        out.append(f'<a href="{html.escape(href)}">{html.escape(address, quote=False)}</a>')
        last = match.end()
    out.append(html.escape(line[last:], quote=False))
    return "".join(out)


def _is_heading(line):
    """A section title: capitals outside its quotes (e.g. STEP 3. ..., EXAMPLE 1. A LINK CALLED "Wikipedia")."""
    bare = re.sub(r'"[^"]*"', "", line)
    return any(c.isalpha() for c in bare) and bare == bare.upper()


def _anchor(title):
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


def render(text=None):
    """(title, subtitle, body HTML) for templates/guide.html."""
    lines = (guide_text() if text is None else text).split("\n")
    title, subtitle = lines[0], lines[1]
    blocks, block = [], []
    for line in lines[2:]:
        if line.strip():
            block.append(line)
        elif block:
            blocks.append(block)
            block = []
    if block:
        blocks.append(block)

    parts, heading = [], None
    for block in blocks:
        if all(_RULE.match(line) for line in block):
            continue
        rows = [line for line in block if not _RULE.match(line)]
        if block[0] != rows[0] or len(rows) == 1 and _RULE.match(block[-1]):
            # A PART title, set between two lines of "=" in the text.
            parts.append(f'<h2 id="{_anchor(rows[0])}">{_inline(rows[0])}</h2>')
            rows = rows[1:]
            if not rows:
                continue
        if _is_heading(rows[0]):
            heading = rows[0]
            parts.append(f'<h3 id="{_anchor(heading)}">{_inline(heading)}</h3>')
            rows = rows[1:]
        items = []
        for line in rows:
            picture = _PICTURE.match(line)
            if picture:
                name = picture.group(1)
                if not (EXAMPLES_DIR / name).is_file():
                    raise ValueError(f"guide picture missing: {name}")
                parts.append(f'<figure><img src="/guide/examples/{name}" alt="Picture for {html.escape(heading or title)}">'
                             f"</figure>")
            else:
                items.append(line)
        if not items:
            continue
        numbered = [_NUMBERED.match(line) for line in items]
        if all(numbered):
            parts.append("<ol>" + "".join(f'<li value="{m.group(1)}">{_inline(m.group(2))}</li>' for m in numbered)
                         + "</ol>")
        elif len(items) > 1 and items[0].endswith(":") and all(numbered[1:]):
            parts.append(f"<p>{_inline(items[0])}</p><ol>"
                         + "".join(f'<li value="{m.group(1)}">{_inline(m.group(2))}</li>' for m in numbered[1:])
                         + "</ol>")
        elif len(items) > 1 and items[0].endswith(":"):
            parts.append(f"<p>{_inline(items[0])}</p><ul>"
                         + "".join(f"<li>{_inline(line)}</li>" for line in items[1:]) + "</ul>")
        else:
            parts.extend(f"<p>{_inline(line)}</p>" for line in items)
    return title, subtitle, "\n".join(parts)
