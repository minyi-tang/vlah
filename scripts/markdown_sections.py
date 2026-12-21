"""Read the second-level sections of a Markdown text the way a reader sees them."""

import re
import textwrap

# Code comes first, so that a <!-- inside it stays text.
CODE_OR_COMMENT_PATTERN = re.compile(
    r"^ {0,3}(?P<fence>`{3,}|~{3,}).*?(?:^ {0,3}(?P=fence)[`~]*[ \t]*$|\Z)"
    r"|`[^`\n]+`"
    r"|(?P<comment><!--.*?(?:-->|\Z))",
    re.DOTALL | re.MULTILINE,
)
SECTION_PATTERN = re.compile(r"^ {0,3}##[ \t]+(.*?)[ \t]*#*[ \t]*$", re.MULTILINE)


def show_code_or_comment(match: re.Match[str]) -> str:
    if match["comment"] is not None:
        return ""
    elif match["fence"] is not None:
        # Four spaces keep it code, and no heading in it counts as one.
        return textwrap.indent(match[0], "    ")
    else:
        return match[0]


def read_sections(markdown: str) -> dict[str, str]:
    """Map each ## heading to its text, without HTML comments.

    A heading inside a fenced code block is an example, not a section.
    """
    visible_text = CODE_OR_COMMENT_PATTERN.sub(
        show_code_or_comment, markdown.replace("\r\n", "\n")
    )
    # What stands before the first heading, then each heading followed by its text.
    parts = SECTION_PATTERN.split(visible_text)
    sections: dict[str, str] = {}
    for title, text in zip(parts[1::2], parts[2::2], strict=True):
        sections[title] = f"{sections.get(title, '')}\n{text}".strip()
    return sections
