"""The links between the documents (README.md, CONTRIBUTING.md, docs/*.md) lead somewhere: every
link and picture to a file of the repository names one that is there, and every #anchor a
heading of that file, as GitHub makes the anchor of a heading. No heading is written inside a
block of HTML, where GitHub shows it as text and gives it no anchor."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCUMENTS = [ROOT / "README.md", ROOT / "CONTRIBUTING.md", *sorted((ROOT / "docs").glob("*.md"))]
LINK = re.compile(r"\]\(([^)\s]+)\)|(?:src|srcset)=\"([^\"]+)\"")


# A block of HTML (CommonMark) runs from a line that begins with a tag, after a blank line or a
# heading, to the next blank line: a heading written right under its last line is text of the
# block, shown as "## …" and given no anchor.
HTML_START = re.compile(r" {0,3}</?[A-Za-z]")
HEADING = re.compile(r"#+ (.*)")


def headings(path: Path) -> list[tuple[int, str, bool]]:
    """The headings of a document outside its code blocks: (line, text, whether a block of HTML
    swallows it)."""
    found, in_code, in_html, before = [], False, False, ""
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.startswith("```"):
            in_code = not in_code
        elif not in_code:
            if not line.strip():
                in_html = False
            elif not in_html and (not before.strip() or HEADING.match(before)) \
                    and HTML_START.match(line):
                in_html = True
            match = HEADING.match(line)
            if match:
                found.append((n, match.group(1), in_html))
        before = line
    return found


def anchors(path: Path) -> set[str]:
    """The anchors GitHub gives the headings of a document (outside code blocks and blocks of
    HTML)."""
    found = set()
    for _line, text, swallowed in headings(path):
        if not swallowed:
            found.add(re.sub(r"[^\w\- ]", "", text.strip().lower()).replace(" ", "-"))
    return found


def links(path: Path) -> list[str]:
    text = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.DOTALL)
    return [a or b for a, b in LINK.findall(text)]


def test_the_documents_are_there():
    assert len(DOCUMENTS) >= 8 and all(p.exists() for p in DOCUMENTS)


def test_every_link_between_the_documents_leads_somewhere():
    broken = []
    for doc in DOCUMENTS:
        for target in links(doc):
            if re.match(r"[a-z]+:", target):
                continue  # an address on the web
            file, _, anchor = target.partition("#")
            path = (doc.parent / file).resolve() if file else doc
            if not path.exists():
                broken.append(f"{doc.relative_to(ROOT)}: {target} (no such file)")
            elif anchor and path.suffix == ".md" and anchor not in anchors(path):
                broken.append(f"{doc.relative_to(ROOT)}: {target} (no such heading)")
    assert broken == []


def test_no_heading_is_written_inside_a_block_of_html():
    swallowed = [f"{doc.relative_to(ROOT)}:{line}: {text}" for doc in DOCUMENTS
                 for line, text, inside in headings(doc) if inside]
    assert swallowed == [], "a blank line parts a heading from the HTML above it"


def test_what_a_block_of_html_swallows(tmp_path):
    made_up = tmp_path / "made-up.md"
    made_up.write_text('# Title\n<p align="center">\n  <img src="a.png">\n</p>\n## Swallowed\n\n'
                       "<p>\n</p>\n\n## Parted\nText with <b>bold</b>\n## After a paragraph\n"
                       "```\n<p>\n## In code\n```\n", encoding="utf-8")
    assert [(text, inside) for _line, text, inside in headings(made_up)] == [
        ("Title", False), ("Swallowed", True), ("Parted", False), ("After a paragraph", False)]
    assert "swallowed" not in anchors(made_up)
    assert {"title", "parted", "after-a-paragraph"} <= anchors(made_up)
