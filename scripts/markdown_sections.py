"""Read the second-level sections of a Markdown text the way a reader sees them."""

import re

COMMENT_PATTERN = re.compile(r"<!--.*?-->", re.DOTALL)
FENCE_PATTERN = re.compile(r"^ {0,3}(`{3,}|~{3,})")
SECTION_PATTERN = re.compile(r"^ {0,3}##[ \t]+(.*?)[ \t]*#*[ \t]*$")


def read_sections(markdown: str) -> dict[str, str]:
    """Map each ## heading to its text, without HTML comments.

    A heading inside a fenced code block is an example, not a section.
    """
    lines_by_title: dict[str, list[str]] = {}
    open_section: list[str] = []
    fence_marker: str | None = None
    for line in COMMENT_PATTERN.sub("", markdown).splitlines():
        fence_match = FENCE_PATTERN.match(line)
        heading_match = SECTION_PATTERN.match(line)
        if fence_marker is not None:
            open_section.append(line)
            if fence_match is not None and fence_match[1].startswith(fence_marker):
                fence_marker = None
            else:
                pass
        elif fence_match is not None:
            open_section.append(line)
            fence_marker = fence_match[1]
        elif heading_match is not None:
            open_section = lines_by_title.setdefault(heading_match[1], [])
        else:
            open_section.append(line)
    return {title: "\n".join(lines).strip() for title, lines in lines_by_title.items()}
