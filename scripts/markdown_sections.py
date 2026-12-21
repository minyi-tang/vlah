"""Read a Markdown text the way GitHub shows it: without comments, section by section."""

import re
import textwrap

# Code comes first, so that a <!-- inside it stays text. A comment that starts a line
# runs to its end mark or to the end of the text. One inside a line ends within its
# paragraph, or it is text too.
CODE_OR_COMMENT_PATTERN = re.compile(
    r"^[ \t]*(?P<fence>`{3,}|~{3,}).*?(?:^[ \t]*(?P=fence)[`~]*[ \t]*$|\Z)"
    r"|`[^`\n]+`"
    r"|(?P<comment>^ {0,3}<!--.*?(?:-->|\Z)|<!--(?:(?!\n[ \t]*\n).)*?-->)",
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


def read_visible_text(markdown: str) -> str:
    return CODE_OR_COMMENT_PATTERN.sub(
        show_code_or_comment, markdown.replace("\r\n", "\n")
    )


def read_sections(markdown: str) -> dict[str, str]:
    """Map each ## heading to its visible text.

    A heading inside a fenced code block is an example, not a section.
    """
    # What stands before the first heading, then each heading followed by its text.
    parts = SECTION_PATTERN.split(read_visible_text(markdown))
    sections: dict[str, str] = {}
    for title, text in zip(parts[1::2], parts[2::2], strict=True):
        sections[title] = f"{sections.get(title, '')}\n{text}".strip()
    return sections
