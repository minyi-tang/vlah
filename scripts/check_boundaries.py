#!/usr/bin/env python3
"""Check which module may import which: the boundaries AGENTS.md sets in prose.

Components meet only at their api.py, core code depends on ports and not on adapters,
the bookkeeping components reach no model, and the testbed and vlah stay apart. An
exception is listed below with its reason, and has to go once nothing needs it.
"""

import ast
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from importlib.util import resolve_name
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
CHECKED_DIRECTORIES = ("vlah", "testbed", "tests")

# The composition root builds a herd out of concrete components, so it may name them.
COMPOSITION_ROOT = "vlah/runtime/"
RUNTIME_IMPORTERS = (COMPOSITION_ROOT, "vlah/cli/", "vlah/observatory/")
BOOKKEEPER_PATTERN = re.compile(
    r"vlah/core/(?:indexer|router|queue|eval|budget|integrator)/"
)
MODEL_PACKAGES = (
    "vlah.ports.model",
    "vlah.ports.harness",
    "vlah.adapters.harness",
    "vlah.adapters.model",
    "anthropic",
    "openai",
)
# A module inside a component. The tools are one too, though they live outside vlah/core/.
COMPONENT_PATTERN = re.compile(r"(vlah\.core\.\w+|vlah\.tools)\.(\w+)")
ADAPTER_PATH_PATTERN = re.compile(r"vlah/adapters/(\w+)/(\w+)/")
ADAPTER_MODULE_PATTERN = re.compile(r"vlah\.adapters\.(\w+)\.(\w+)")
TEST_MODULE_PATTERN = re.compile(r"tests\.(?:\w+\.)*test_\w+")
# The container executors reuse the local executor's sessions, traces and workspaces,
# and every executor reuses the sandbox's egress policy.
SHARED_ADAPTER_PACKAGES = (
    "vlah.adapters.executor.local",
    "vlah.adapters.executor.sandbox",
)

KNOWN_EXCEPTIONS: dict[tuple[str, str], str] = {
    (
        "vlah/core/blackboard/layout.py",
        "vlah.adapters.store.git.store",
    ): "open_blackboard builds the git store; it belongs in the runtime",
    (
        "vlah/core/indexer/indexer.py",
        "vlah.ports.model",
    ): "the Indexer embeds text and never asks for a completion",
    (
        "vlah/core/stop/rules.py",
        "vlah.core.budget.meter",
    ): "the stop rules read the meter's own counters",
    (
        "vlah/cli/charter.py",
        "vlah.core.problem.loader",
    ): "the command line loads the problem before a runtime exists",
}


@dataclass(frozen=True, kw_only=True)
class Import:
    """One import statement's target, as a dotted module name."""

    path: str
    line_number: int
    module: str


def is_within(module: str, packages: tuple[str, ...]) -> bool:
    return any(
        module == package or module.startswith(f"{package}.") for package in packages
    )


def explain_forbidden_import(
    path: str, module: str, repository_root: Path
) -> str | None:
    """Say which boundary an import crosses, or None when it is allowed."""
    component_match = COMPONENT_PATTERN.match(module)
    adapter_path_match = ADAPTER_PATH_PATTERN.match(path)
    adapter_module_match = ADAPTER_MODULE_PATTERN.match(module)
    if path.startswith("testbed/"):
        if is_within(module, ("vlah",)):
            return "the testbed never imports vlah"
        else:
            return None
    elif path.startswith("tests/"):
        if TEST_MODULE_PATTERN.fullmatch(module):
            return "a test file never imports another; share through tests/fixtures/"
        else:
            return None
    elif is_within(module, ("testbed",)) and not is_within(
        module, ("testbed.integrator",)
    ):
        return "vlah reaches the testbed over HTTP; only testbed.integrator is shared"
    elif is_within(module, ("tests",)):
        return "vlah never imports its tests"
    elif is_within(module, ("vlah.cli",)) and not path.startswith("vlah/cli/"):
        return "only the command line imports vlah.cli"
    elif is_within(module, ("vlah.runtime",)) and not path.startswith(
        RUNTIME_IMPORTERS
    ):
        return "the runtime is built from this code, never the other way round"
    elif path.startswith("vlah/core/") and is_within(module, ("vlah.adapters",)):
        return "core code depends on vlah.ports, never on an adapter"
    elif BOOKKEEPER_PATTERN.match(path) and is_within(module, MODEL_PACKAGES):
        return "plain code keeps the books: no model calls here (D13)"
    elif (
        path.startswith("vlah/core/")
        and path != "vlah/core/types/clock.py"
        and module == "time"
    ):
        return "take a Clock from vlah/core/types/clock.py"
    elif (
        component_match is not None
        and component_match[2] != "api"
        and not path.startswith(
            (f"{component_match[1].replace('.', '/')}/", COMPOSITION_ROOT)
        )
        and is_module(f"{component_match[1]}.api", repository_root)
    ):
        return f"import {component_match[1]}.api, not the component's inside"
    elif (
        adapter_path_match is not None
        and adapter_module_match is not None
        and adapter_path_match[1] == adapter_module_match[1]
        and adapter_path_match[2] != adapter_module_match[2]
        and (repository_root / adapter_module_match[0].replace(".", "/")).is_dir()
        and not is_within(module, SHARED_ADAPTER_PACKAGES)
    ):
        return "an adapter never imports its sibling; move shared code above both"
    else:
        return None


def is_module(name: str, repository_root: Path) -> bool:
    location = repository_root / name.replace(".", "/")
    return location.is_dir() or location.with_suffix(".py").is_file()


def read_imports(file: Path, repository_root: Path) -> Iterator[Import]:
    path = file.relative_to(repository_root)
    for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            modules = {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            # The dots of a relative import count from the file's own package.
            source = resolve_name(
                f"{'.' * node.level}{node.module or ''}", ".".join(path.parent.parts)
            )
            # In "from vlah.core.eval import api" the name is itself a module.
            modules = {
                (
                    f"{source}.{alias.name}"
                    if is_module(f"{source}.{alias.name}", repository_root)
                    else source
                )
                for alias in node.names
            }
        else:
            continue
        for module in sorted(modules):
            yield Import(path=path.as_posix(), line_number=node.lineno, module=module)


def find_violations(
    repository_root: Path, exceptions: dict[tuple[str, str], str]
) -> list[str]:
    violations: list[str] = []
    used_exceptions: set[tuple[str, str]] = set()
    for directory in CHECKED_DIRECTORIES:
        for file in sorted((repository_root / directory).rglob("*.py")):
            for found in read_imports(file, repository_root):
                reason = explain_forbidden_import(
                    found.path, found.module, repository_root
                )
                if reason is None:
                    pass
                elif (found.path, found.module) in exceptions:
                    used_exceptions.add((found.path, found.module))
                else:
                    violations.append(
                        f"{found.path}:{found.line_number}: imports {found.module}: "
                        f"{reason}"
                    )
    violations.extend(
        f"{path}: no longer imports {module}; remove its entry from KNOWN_EXCEPTIONS"
        for path, module in sorted(set(exceptions) - used_exceptions)
    )
    return violations


def main() -> int:
    violations = find_violations(REPOSITORY_ROOT, KNOWN_EXCEPTIONS)
    for violation in violations:
        print(violation, file=sys.stderr)
    if violations:
        print(
            f"{len(violations)} import boundary violation(s). AGENTS.md has the rules.",
            file=sys.stderr,
        )
        return 1
    else:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
else:
    pass
