"""Read-isolated testbed workers; only public runtime files and each worker's files are readable."""

import inspect
import shutil
import struct
import sys
import sysconfig
from dataclasses import dataclass
from pathlib import Path

from testbed.integrator.core import IntegratorConfig
from vlah.adapters.executor.local.workspace import sandbox_paths
from vlah.adapters.executor.sandbox.api import WrappedCommand
from vlah.adapters.executor.sandbox.macos import quoted
from vlah.adapters.executor.sandbox.sandbox import LAYER_MACOS, ProcessSandbox
from vlah.core.types.ids import ActorId
from vlah.core.types.params import EgressPolicy
from vlah.ports.errors import NotSupportedError

PUBLIC_TESTBED_MODULES = (
    "__init__.py",
    "problem_api.py",
    "cli/__init__.py",
    "cli/client.py",
    "cli/main.py",
)
# note (Copilot): These are macOS system runtimes, not operator deployment directories.
SYSTEM_READ_PATHS = tuple(
    Path(path) for path in ("/System", "/usr", "/bin", "/sbin", "/Library")
)
# note (Claude): Mach-O values from Apple's loader.h and fat.h. A macOS binary is
# 64-bit little-endian; a universal one puts a big-endian table of slices in front.
MACH_O_MAGIC = 0xFEEDFACF
MACH_O_HEADER_BYTES = 32
# The third field of a table entry is its slice's offset in the file.
FAT_ENTRY_FORMATS = {0xCAFEBABE: ">5I", 0xCAFEBABF: ">2I2Q2I"}
# The load commands that name a library: LC_LOAD_DYLIB, LC_LOAD_WEAK_DYLIB,
# LC_REEXPORT_DYLIB, LC_LAZY_LOAD_DYLIB and LC_LOAD_UPWARD_DYLIB.
LIBRARY_LOAD_COMMANDS = frozenset({0xC, 0x80000018, 0x8000001F, 0x20, 0x80000023})


def linked_library_names(binary: Path) -> set[str]:
    """The shared libraries a Mach-O file asks the loader for, by the names it uses."""
    content = binary.read_bytes()
    (magic,) = struct.unpack_from(">I", content)
    if magic in FAT_ENTRY_FORMATS:
        entry_format = FAT_ENTRY_FORMATS[magic]
        (slice_count,) = struct.unpack_from(">I", content, 4)
        slice_offsets = [
            struct.unpack_from(
                entry_format, content, 8 + index * struct.calcsize(entry_format)
            )[2]
            for index in range(slice_count)
        ]
    else:
        slice_offsets = [0]
    names: set[str] = set()
    for slice_offset in slice_offsets:
        magic, _, _, _, command_count = struct.unpack_from("<5I", content, slice_offset)
        if magic == MACH_O_MAGIC:
            command_offset = slice_offset + MACH_O_HEADER_BYTES
            for _ in range(command_count):
                command, command_bytes, name_offset = struct.unpack_from(
                    "<3I", content, command_offset
                )
                if command in LIBRARY_LOAD_COMMANDS:
                    name = content[
                        command_offset + name_offset : command_offset + command_bytes
                    ]
                    names.add(name.split(b"\0", 1)[0].decode())
                else:
                    pass
                command_offset += command_bytes
        else:
            pass
    return names


def interpreter_libraries() -> tuple[Path, ...]:
    """The library files this interpreter and its extension modules load, at any depth.

    Homebrew's Python takes OpenSSL, SQLite, xz and mpdecimal from their own packages.
    """
    pending = [
        Path(sys.executable).resolve(),
        # note (Claude): In a virtual environment platstdlib is the environment's own
        # folder, which holds no extension modules; stdlib is the installation's.
        *(Path(sysconfig.get_path("stdlib")) / "lib-dynload").glob("*.so"),
    ]
    libraries: set[Path] = set()
    while pending:
        for name in linked_library_names(pending.pop()):
            library = Path(name).resolve()
            # note (Claude): A name that starts with @ is relative to the binary asking,
            # so it stays in a folder workers already read. A system library is in the
            # loader's shared cache, not a file.
            if name.startswith("/") and library.is_file() and library not in libraries:
                libraries.add(library)
                pending.append(library)
            else:
                pass
    return tuple(sorted(libraries))


def stage_worker_runtime(destination: Path) -> Path:
    """Copy importable runtime code, not the source repository or testbed operator modules."""
    destination.mkdir(parents=True)
    package_root = Path(__file__).resolve().parents[1]
    for source in sorted(package_root.rglob("*.py")):
        if "__pycache__" in source.parts:
            continue
        else:
            output = destination / "vlah" / source.relative_to(package_root)
            output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, output)
    testbed_root = Path(inspect.getfile(IntegratorConfig)).resolve().parents[1]
    for relative in PUBLIC_TESTBED_MODULES:
        source = testbed_root / relative
        output = destination / "testbed" / relative
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, output)
    return destination


@dataclass(kw_only=True)
class TestbedSandbox(ProcessSandbox):
    worker_runtime: Path
    runtime_read_paths: tuple[Path, ...] = ()

    def require_enforcement(self) -> None:
        if self.layer_two != LAYER_MACOS or self.allow_unenforced:
            raise NotSupportedError(
                "testbed workers require the macOS read-allowlist sandbox; "
                "the generic egress sandbox does not hide operator files"
            )
        else:
            source_root = Path(__file__).resolve().parents[2]
            operator_paths = (
                *self.protected_directories,
                Path.home() / ".vlah-private",
            )
            for path in self.runtime_read_paths:
                resolved = path.resolve(strict=True)
                if source_root.is_relative_to(resolved) or resolved.is_relative_to(
                    source_root
                ):
                    raise ValueError(
                        f"sandbox_read_paths must not expose the source repository: {path}"
                    )
                elif any(
                    protected.resolve().is_relative_to(resolved)
                    or resolved.is_relative_to(protected.resolve())
                    for protected in operator_paths
                ):
                    raise ValueError(
                        f"sandbox_read_paths must not expose operator files: {path}"
                    )
                else:
                    pass

    def wrap(
        self,
        agent: ActorId,
        argv: tuple[str, ...],
        env: dict[str, str],
        policy: EgressPolicy,
    ) -> WrappedCommand:
        self.require_enforcement()
        sandbox_root = Path(env["VLAH_SANDBOX"]).resolve(strict=True)
        for name in ("HOME", "TMPDIR"):
            directory = Path(env[name])
            if not directory.resolve().is_relative_to(sandbox_root):
                raise ValueError(f"{name} must stay inside the worker sandbox")
            else:
                directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        wrapped = super().wrap(agent, argv, env, policy)
        profile = self.work_directory / f"{agent}.sb"
        paths = sandbox_paths(sandbox_root)
        git_directory = paths.target / ".git"
        read_paths = (
            *SYSTEM_READ_PATHS,
            Path(sys.prefix),
            Path(sys.base_prefix),
            *interpreter_libraries(),
            self.worker_runtime,
            *self.runtime_read_paths,
        )
        rules = [
            "(deny file-read* file-write*)",
            "(allow file-read-metadata)",
            # note (Copilot): The macOS loader opens the root directory before exec.
            '(allow file-read* (literal "/"))',
            "(deny process-info*)",
            "(allow process-info* (target self))",
            '(deny mach-lookup (global-name "com.apple.securityd"))',
            *(
                (
                    f"(allow file-read* (subpath {quoted(str(path.resolve()))}))"
                    if path.is_dir()
                    else f"(allow file-read* (literal {quoted(str(path.resolve()))}))"
                )
                for path in read_paths
            ),
            f"(allow file-read* file-write* (subpath {quoted(str(sandbox_root))}))",
            '(allow file-read* file-write* (subpath "/dev"))',
            # note (Claude): The driver runs git in both clones outside this sandbox, so
            # the worker must not be able to plant configuration or hooks there, nor
            # swap either directory for one that carries them.
            *(
                f"(deny file-write* (subpath {quoted(str(path))}))"
                for path in (
                    paths.blackboard,
                    git_directory / "config",
                    git_directory / "hooks",
                    git_directory / "info",
                )
            ),
            *(
                f"(deny file-write* (literal {quoted(str(path))}))"
                for path in (paths.target, git_directory)
            ),
        ]
        with profile.open("a", encoding="utf-8") as output:
            output.write("\n".join(rules) + "\n")
        return wrapped
