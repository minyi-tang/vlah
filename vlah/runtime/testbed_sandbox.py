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
# note (Claude): Layouts from Apple's loader.h and fat.h. A macOS binary is 64-bit
# little-endian; a universal one puts a big-endian table of its slices in front.
FAT_MAGIC = 0xCAFEBABE
FAT_HEADER = struct.Struct(">2I")  # magic, slice count
FAT_ENTRY = struct.Struct(">5I")  # cputype, cpusubtype, offset, size, align
MACH_O_MAGIC = 0xFEEDFACF
MACH_O_HEADER = struct.Struct("<8I")  # magic, three type fields, command count, ...
LOAD_COMMAND = struct.Struct("<3I")  # command, its size, offset of the name in it
# note (Claude): LC_LOAD_DYLIB, LC_LOAD_WEAK_DYLIB, LC_REEXPORT_DYLIB and
# LC_LOAD_UPWARD_DYLIB: the commands that make the loader open a library.
LIBRARY_LOAD_COMMANDS = frozenset({0xC, 0x80000018, 0x8000001F, 0x80000023})
LOADER_PATH = "@loader_path"


def linked_library_names(binary: Path) -> set[str]:
    """The shared libraries a Mach-O file asks the loader for, by the names it uses."""
    binary_bytes = binary.read_bytes()
    fat_magic, slice_count = FAT_HEADER.unpack_from(binary_bytes)
    if fat_magic == FAT_MAGIC:
        fat_entries = binary_bytes[
            FAT_HEADER.size : FAT_HEADER.size + slice_count * FAT_ENTRY.size
        ]
        slice_offsets = [
            slice_offset
            for _, _, slice_offset, _, _ in FAT_ENTRY.iter_unpack(fat_entries)
        ]
    else:
        slice_offsets = [0]
    library_names: set[str] = set()
    for slice_offset in slice_offsets:
        slice_magic, _, _, _, command_count, _, _, _ = MACH_O_HEADER.unpack_from(
            binary_bytes, slice_offset
        )
        if slice_magic == MACH_O_MAGIC:
            command_offset = slice_offset + MACH_O_HEADER.size
            for _ in range(command_count):
                command, command_bytes, name_offset = LOAD_COMMAND.unpack_from(
                    binary_bytes, command_offset
                )
                if command in LIBRARY_LOAD_COMMANDS:
                    library_name = binary_bytes[
                        command_offset + name_offset : command_offset + command_bytes
                    ]
                    library_names.add(library_name.split(b"\0", 1)[0].decode())
                else:
                    pass
                command_offset += command_bytes
        else:
            pass
    return library_names


def loaded_libraries(binaries: list[Path]) -> tuple[Path, ...]:
    """Library files the loader opens for these binaries and for each library in turn.

    Homebrew's Python takes OpenSSL, SQLite, xz and mpdecimal from their own packages.
    """
    pending = [binary.resolve() for binary in binaries]
    libraries: set[Path] = set()
    while pending:
        binary = pending.pop()
        named_paths = [
            Path(library_name.replace(LOADER_PATH, str(binary.parent), 1))
            for library_name in linked_library_names(binary)
        ]
        # note (Claude): A system library is in the loader's shared cache, not a file.
        # A name under @rpath or @executable_path is not followed: relocatable builds
        # use those for libraries inside the interpreter's own folders.
        found = {
            path.resolve()
            for path in named_paths
            if path.is_absolute() and path.is_file()
        } - libraries
        libraries |= found
        pending.extend(found)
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
        # note (Claude): In a virtual environment platstdlib is the environment's own
        # folder, which holds no extension modules; stdlib is the installation's.
        extension_modules = Path(sysconfig.get_path("stdlib"), "lib-dynload").glob(
            "*.so"
        )
        read_paths = (
            *SYSTEM_READ_PATHS,
            Path(sys.prefix),
            Path(sys.base_prefix),
            *loaded_libraries([Path(sys.executable), *extension_modules]),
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
