#!/usr/bin/env python3
"""Report a setting, contract field or contract method that nothing in production uses.

A member is used when production code reads an attribute of its name. Types are not
followed. So a member that shares its name with a used one is missed, and one that is
read another way, such as through getattr or as JSON, is a false alarm. An entry in
KNOWN_EXCEPTIONS lets a member stay unused, and has to go once nothing needs it.
"""

import ast
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]

# A use in a test double connects nothing.
TEST_DOUBLE_PREFIXES = ("vlah/adapters/memory/", "vlah/testing/")
# The contracts between components, and the settings a problem folder holds.
CONTRACT_PATTERN = re.compile(
    r"vlah/(?:ports/.+|(?:.+/)?api|arms/config|core/types/(?:params|sources))\.py"
)
# An adapter's part of herd.yaml is parsed into a class with one of these endings.
SETTINGS_CLASS_SUFFIXES = ("Alias", "Config", "Resources", "Settings")

# A planned member waits for the change its reason names. A forgotten one waits for a
# decision: connect it, or remove it in a contract-only pull request.
KNOWN_EXCEPTIONS: dict[str, str] = {
    "ApproachState.approach_id": "forgotten: see Indexer.approach_state",
    "ArmConfig.fork": "planned: checkpoints, after H1 (#3, Wave 3)",
    "ArmConfig.librarian": "planned: the Librarian, after H1 (#3); S2 has it on already",
    "ArmConfig.planner": "planned: the Planner (#3, Wave 3)",
    "ArmConfig.prescreen": "planned: a comparison of its own after H1 (D78)",
    "ArmConfig.restart_path": "on purpose: every arm has it, and the arm table says so",
    "ArmConfig.router_rule1": "false alarm: a router rule names it in enabled_by",
    "ArmConfig.router_rule6_baseline_push": (
        "false alarm: a router rule names it in enabled_by"
    ),
    "ArmConfig.router_rules_2_5": "false alarm: a router rule names it in enabled_by",
    "ArmConfig.worker_compose_tasks": (
        "forgotten: S2 has it on, but no compose task ever goes to a worker (D64)"
    ),
    "BudgetView.machine_hours_by_approach": (
        "forgotten: the meter fills it, nothing shows it"
    ),
    "BudgetView.machine_hours_by_role": "forgotten: the meter fills it, nothing shows it",
    "ChatMessage.content": "planned: the first role that calls a model, after H1 (#3)",
    "Diff.omitted_count": "forgotten: the rendered text already gives the number",
    "EvalResponse.degraded_sources": "planned: calibration between judge levels (#14)",
    "EvalResponse.similar": "false alarm: the worker receives it as JSON",
    "Executor.checkpoint": "planned: checkpoints, after H1 (#3, Wave 3)",
    "Harness.export_state": "planned: checkpoints, after H1 (#3, Wave 3)",
    "Harness.import_state": "planned: checkpoints, after H1 (#3, Wave 3)",
    "Harness.supports_checkpoint": "planned: checkpoints, after H1 (#3, Wave 3)",
    "Harness.supports_tool_hooks": (
        "forgotten: nothing asks; interrupts also arrive with every herd tool call"
    ),
    "HerdConfig.human": "planned: channels other than the terminal (docs/sdk.md)",
    "HostRule.purpose": "on purpose: tells a reader of egress.yaml why a host is allowed",
    "Human.receive": "planned: vlah answer (#186)",
    "HumanMessage.sender": "planned: a conversation with the lead agent (#3, Wave 3)",
    "Indexer.approach_state": "forgotten: only tests call it",
    "Indexer.reuse_count": "forgotten: only tests call it; metrics() counts for itself",
    "Limits.days": "forgotten: vlah run takes the length of a run from --hours",
    "ModelReply.content": "planned: the first role that calls a model, after H1 (#3)",
    "Paired.n_items": "false alarm: stored with the result as JSON",
    "Paired.n_reps": "false alarm: stored with the result as JSON",
    "Params.accept_rule": "forgotten: strict is accepted and changes nothing",
    "Params.attention_minutes_per_day": "planned: the attention queue (#3, Wave 3)",
    "Params.digest_max_tokens": "planned: the Librarian, after H1 (#3)",
    "Problem.spec_markdown": "forgotten: workers read spec.md from the blackboard",
    "SourceBudget.allocated_by": "planned: the Planner (#3, Wave 3)",
    "SourceDecl.attribution": "planned: the first push judge (docs/DECISIONS.md)",
    "SourceDecl.compare_against": "planned: the first push judge (docs/DECISIONS.md)",
    "SourceDecl.escalate_on_request": "planned: the first push judge (docs/DECISIONS.md)",
    "SourceDecl.readable_by": (
        "forgotten: workers never get a judge's definition, whatever this says"
    ),
    "SourceDecl.require_parseable_latency": "false alarm: pydantic calls it",
    "SourceDecl.trust": "planned: calibration (#14) and the Planner (#3, Wave 3)",
    "StandingMetrics.prediction_error_by_agent": (
        "false alarm: stored in a recording as JSON"
    ),
    "StandingMetrics.prediction_error_by_approach": (
        "false alarm: stored in a recording as JSON"
    ),
    "ToolCall.arguments": "planned: the first role that calls a model, after H1 (#3)",
    "ToolDefinition.input_schema": (
        "planned: the first role that calls a model, after H1 (#3)"
    ),
}


@dataclass(frozen=True, kw_only=True)
class Member:
    """One field or method of a contract or settings class."""

    path: str
    line_number: int
    class_name: str
    name: str


def find_members(path: str, tree: ast.Module) -> Iterator[Member]:
    is_contract = CONTRACT_PATTERN.fullmatch(path) is not None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and (
            is_contract or node.name.endswith(SETTINGS_CLASS_SUFFIXES)
        ):
            # An error has no annotations: its constructor sets its fields on self.
            line_numbers = {
                inner.attr: inner.lineno
                for inner in ast.walk(node)
                if isinstance(inner, ast.Attribute)
                and isinstance(inner.ctx, ast.Store)
                and isinstance(inner.value, ast.Name)
                and inner.value.id == "self"
            }
            for statement in node.body:
                if isinstance(statement, ast.AnnAssign) and isinstance(
                    statement.target, ast.Name
                ):
                    line_numbers[statement.target.id] = statement.lineno
                elif isinstance(statement, ast.FunctionDef | ast.AsyncFunctionDef):
                    line_numbers[statement.name] = statement.lineno
                else:
                    pass
            for name, line_number in line_numbers.items():
                # Python itself calls a method such as __call__.
                if not name.startswith("__"):
                    yield Member(
                        path=path,
                        line_number=line_number,
                        class_name=node.name,
                        name=name,
                    )
                else:
                    pass
        else:
            pass


def find_used_names(
    node: ast.AST, enclosing_methods: frozenset[str] = frozenset()
) -> set[str]:
    """Collect the attribute names that the code under this node reads.

    A method that reads its own name only passes the call on, as a wrapper does. That
    connects nothing until other code calls the wrapper.
    """
    used_names: set[str] = set()
    if (
        isinstance(node, ast.Attribute)
        and isinstance(node.ctx, ast.Load)
        and node.attr not in enclosing_methods
    ):
        used_names.add(node.attr)
    else:
        pass
    for child in ast.iter_child_nodes(node):
        if isinstance(node, ast.ClassDef) and isinstance(
            child, ast.FunctionDef | ast.AsyncFunctionDef
        ):
            used_names |= find_used_names(child, enclosing_methods | {child.name})
        else:
            used_names |= find_used_names(child, enclosing_methods)
    return used_names


def find_violations(repository_root: Path, exceptions: dict[str, str]) -> list[str]:
    members: list[Member] = []
    used_names: set[str] = set()
    for file in sorted((repository_root / "vlah").rglob("*.py")):
        path = file.relative_to(repository_root).as_posix()
        if path.startswith(TEST_DOUBLE_PREFIXES):
            continue
        else:
            tree = ast.parse(file.read_text(encoding="utf-8"))
            members.extend(find_members(path, tree))
            used_names |= find_used_names(tree)
    violations: list[str] = []
    needed_exceptions: set[str] = set()
    for member in members:
        qualified_name = f"{member.class_name}.{member.name}"
        if member.name in used_names:
            pass
        elif qualified_name in exceptions:
            needed_exceptions.add(qualified_name)
        else:
            violations.append(
                f"{member.path}:{member.line_number}: nothing in production uses "
                f"{qualified_name}"
            )
    violations.extend(
        f"{qualified_name} is used now, or gone; remove its entry from KNOWN_EXCEPTIONS"
        for qualified_name in sorted(set(exceptions) - needed_exceptions)
    )
    return violations


def main() -> int:
    violations = find_violations(REPOSITORY_ROOT, KNOWN_EXCEPTIONS)
    for violation in violations:
        print(violation, file=sys.stderr)
    if violations:
        print(
            "An unused member needs a use in production code. If a later change will "
            "add one, or this check cannot see it, list the member in KNOWN_EXCEPTIONS "
            "in scripts/check_unused_contracts.py with the reason.",
            file=sys.stderr,
        )
        return 1
    else:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
else:
    pass
