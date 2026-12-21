"""A design doc is accepted only with a dated name, a status and every section."""

from pathlib import Path

import pytest

from scripts import check_design_docs
from scripts.check_design_docs import REQUIRED_SECTIONS, find_problems
from scripts.markdown_sections import read_sections

NAME = "2026-12-21-one-driver-per-run.md"
DESIGN = "# One driver per run\n\n- **Status:** Proposed\n\n" + "".join(
    f"## {title}\n\nText.\n\n" for title in REQUIRED_SECTIONS
)
DESIGNS_DIRECTORY = Path(__file__).resolve().parents[3] / "docs" / "designs"


@pytest.mark.parametrize(
    ("name", "markdown", "problem"),
    [
        (NAME, DESIGN, None),
        (NAME, DESIGN.replace("Proposed", "Accepted"), None),
        (
            NAME,
            DESIGN.replace("Proposed", "Superseded by [New](2027-01-01-new.md)"),
            None,
        ),
        ("one-driver-per-run.md", DESIGN, "name the file"),
        ("2026-12-21-One_Driver.md", DESIGN, "name the file"),
        ("2026-13-21-one-driver.md", DESIGN, "is not a date"),
        (NAME, DESIGN.replace("- **Status:** Proposed", ""), "status line"),
        (NAME, DESIGN.replace("Proposed", "Done"), "status line"),
        (
            NAME,
            DESIGN.replace(
                "- **Status:** Proposed", "<!--\n- **Status:** Proposed\n-->"
            ),
            "status line",
        ),
        (
            NAME,
            DESIGN.replace("## Failure modes", "### Failure modes"),
            "add the section",
        ),
        (NAME, DESIGN.replace("Text.", "<!-- What goes wrong. -->", 1), "fill in"),
    ],
)
def test_find_problems(name: str, markdown: str, problem: str | None) -> None:
    problems = find_problems(name, markdown)
    if problem is None:
        assert problems == []
    else:
        assert len(problems) == 1
        assert problem in problems[0]


def test_the_template_has_every_required_section_and_a_valid_status() -> None:
    template = (DESIGNS_DIRECTORY / "TEMPLATE.md").read_text(encoding="utf-8")
    titles = tuple(read_sections(template))
    assert titles[: len(REQUIRED_SECTIONS)] == REQUIRED_SECTIONS
    assert check_design_docs.STATUS_PATTERN.search(template) is not None


def test_a_copied_template_fails_until_it_is_filled_in(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    design = tmp_path / NAME
    design.write_text((DESIGNS_DIRECTORY / "TEMPLATE.md").read_text(encoding="utf-8"))
    assert check_design_docs.main([str(design)]) == 1
    assert capsys.readouterr().err.count("fill in the section") == len(
        REQUIRED_SECTIONS
    )
