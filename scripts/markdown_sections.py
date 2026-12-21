"""Read the sections of a pull request description or a design doc."""

import re

# A comment that lacks its end mark runs to the end of the text.
COMMENT_PATTERN = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
SECTION_PATTERN = re.compile(r"^ {0,3}##[ \t]+(.*?)[ \t]*#*[ \t]*$", re.MULTILINE)


def drop_comments(markdown: str) -> str:
    return COMMENT_PATTERN.sub("", markdown)


def read_sections(markdown: str) -> dict[str, str]:
    """Map each ## heading to the text below it, without comments.

    This knows nothing of code blocks, on purpose. A heading inside one counts as a
    section, and a <!-- inside one hides at most the rest of its own section. So a poor
    description may pass, and a reader will notice. Following Markdown's rules halfway
    did worse: it missed sections that were there and held up a good description.
    """
    # What stands before the first heading, then each heading followed by its text.
    parts = SECTION_PATTERN.split(markdown.replace("\r\n", "\n"))
    sections: dict[str, str] = {}
    for title, text in zip(parts[1::2], parts[2::2], strict=True):
        sections[title] = f"{sections.get(title, '')}\n{drop_comments(text)}".strip()
    return sections
