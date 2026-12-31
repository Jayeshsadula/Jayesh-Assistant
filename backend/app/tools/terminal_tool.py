"""
Terminal tool: a few read-only commands for looking at uploaded files.

To the model it looks like a terminal, but it never starts a program. Each
command below is a small Python function, so it behaves the same on Windows,
macOS and Linux, options that are not listed are refused, and every path goes
through `resolve_inside`, which refuses anything outside the upload folder.
"""

import argparse
import asyncio
import fnmatch
import re
import shlex
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, NoReturn, Tuple

from app.config import get_settings
from app.tools.base import BaseTool
from app.tools.paths import resolve_inside
from app.utils.exceptions import ForbiddenError

FORBIDDEN_CHARACTERS = {"|", ">", "<", "&", ";", "`", "$", "\n"}
MAX_FILE_BYTES = 25_000_000
MAX_OUTPUT_CHARS = 3000


class _Parser(argparse.ArgumentParser):
    """Raises on bad options. The standard parser prints a message and exits the app."""

    def __init__(self, name: str) -> None:
        super().__init__(prog=name, add_help=False, allow_abbrev=False)

    def error(self, message: str) -> NoReturn:
        raise ValueError(f"{self.prog}: {message}")


class TerminalTool(BaseTool):
    name = "terminal"
    description = (
        "Look at files in the user's upload folder with one read-only command: "
        "ls, find, cat, head, tail, wc, grep, pwd, echo or date. grep searches for plain text. "
        "Paths are relative to the upload folder. No pipes, redirects, or other programs."
    )

    def __init__(self) -> None:
        self._root = Path(get_settings().upload_dir).resolve()
        self._commands: Dict[str, Callable[[List[str]], str]] = {
            "cat": self._cat,
            "date": lambda args: datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z"),
            "echo": " ".join,
            "find": self._find,
            "grep": self._grep,
            "head": self._head,
            "ls": self._ls,
            "pwd": lambda args: ".",
            "tail": self._tail,
            "wc": self._wc,
        }

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "A single command, e.g. 'ls -l' or 'head -n 20 notes.txt'.",
                }
            },
            "required": ["command"],
        }

    async def run(self, command: str) -> str:
        if any(ch in command for ch in FORBIDDEN_CHARACTERS):
            return "Command rejected: shell metacharacters are not allowed."

        try:
            tokens = shlex.split(command)
        except ValueError as exc:
            return f"Command rejected: could not parse ({exc})."

        if not tokens:
            return "Empty command."

        name, *args = tokens
        if name not in self._commands:
            return f"Command rejected: '{name}' is not in the allowed list {sorted(self._commands)}."

        self._root.mkdir(parents=True, exist_ok=True)
        try:
            output = await asyncio.to_thread(self._commands[name], args)
        except (ForbiddenError, ValueError) as exc:
            return f"Command rejected: {exc}"
        except OSError:
            return "Command failed: that file could not be read."
        return output[:MAX_OUTPUT_CHARS] or "(no output)"

    # ---------------- Files ----------------

    def _existing(self, relative_path: str) -> Path:
        path = resolve_inside(self._root, relative_path)
        if not path.exists():
            raise ValueError(f"'{relative_path}' does not exist.")
        return path

    def _read(self, relative_path: str) -> str:
        path = self._existing(relative_path)
        if path.is_dir():
            raise ValueError(f"'{relative_path}' is a folder.")
        text = self._text_of(path)
        if text is None:
            raise ValueError(f"'{relative_path}' is not a text file. Use document_reader for PDF and Word files.")
        return text

    def _text_of(self, path: Path) -> str | None:
        """The text in a file, or None if it is not a text file."""
        if path.stat().st_size > MAX_FILE_BYTES:
            raise ValueError(f"'{self._name(path)}' is too large to read.")
        data = path.read_bytes()
        if b"\0" in data:
            return None
        return data.decode("utf-8", errors="replace").replace("\r\n", "\n")

    def _walk(self, start: Path) -> Iterator[Path]:
        for path in sorted(start.iterdir()):
            if path.resolve() != path:
                continue  # a link, which could lead outside or in circles
            yield path
            if path.is_dir():
                yield from self._walk(path)

    def _name(self, path: Path) -> str:
        return path.relative_to(self._root).as_posix() + ("/" if path.is_dir() else "")

    # ---------------- Commands ----------------

    def _ls(self, args: List[str]) -> str:
        parser = _Parser("ls")
        parser.add_argument("-a", action="store_true")
        parser.add_argument("-l", action="store_true")
        parser.add_argument("path", nargs="?", default=".")
        options = parser.parse_args(args)

        target = self._existing(options.path)
        entries = sorted(target.iterdir()) if target.is_dir() else [target]
        lines = []
        for entry in entries:
            name = entry.name + ("/" if entry.is_dir() else "")
            lines.append(f"{entry.stat().st_size:>10}  {name}" if options.l else name)
        return "\n".join(lines)

    def _cat(self, args: List[str]) -> str:
        parser = _Parser("cat")
        parser.add_argument("paths", nargs="+")
        return "\n".join(self._read(path) for path in parser.parse_args(args).paths)

    def _count_and_lines(self, name: str, args: List[str]) -> Tuple[int, List[str]]:
        parser = _Parser(name)
        parser.add_argument("-n", type=int, default=10)
        parser.add_argument("path")
        # Accept the short form as well: `head -20 file` means `head -n 20 file`.
        args = [part for arg in args for part in (["-n", arg[1:]] if re.fullmatch(r"-\d+", arg) else [arg])]
        options = parser.parse_args(args)
        return max(options.n, 0), self._read(options.path).splitlines()

    def _head(self, args: List[str]) -> str:
        count, lines = self._count_and_lines("head", args)
        return "\n".join(lines[:count])

    def _tail(self, args: List[str]) -> str:
        count, lines = self._count_and_lines("tail", args)
        return "\n".join(lines[max(len(lines) - count, 0):])

    def _wc(self, args: List[str]) -> str:
        parser = _Parser("wc")
        parser.add_argument("-l", action="store_true")
        parser.add_argument("path")
        options = parser.parse_args(args)

        text = self._read(options.path)
        lines = len(text.splitlines())
        return f"{lines} lines" if options.l else f"{lines} lines, {len(text.split())} words, {len(text)} characters"

    def _grep(self, args: List[str]) -> str:
        parser = _Parser("grep")
        parser.add_argument("-i", action="store_true")
        parser.add_argument("-n", action="store_true", help="accepted; line numbers are always shown")
        parser.add_argument("-r", action="store_true", help="accepted; folders are always searched")
        parser.add_argument("text")
        parser.add_argument("path", nargs="?", default=".")
        options = parser.parse_args(args)

        target = self._existing(options.path)
        wanted = options.text.lower() if options.i else options.text
        matches = []
        for path in self._walk(target) if target.is_dir() else [target]:
            text = self._text_of(path) if path.is_file() else None
            for number, line in enumerate((text or "").splitlines(), start=1):
                if wanted in (line.lower() if options.i else line):
                    matches.append(f"{self._name(path)}:{number}:{line}")
        return "\n".join(matches)

    def _find(self, args: List[str]) -> str:
        parser = _Parser("find")
        parser.add_argument("path", nargs="?", default=".")
        parser.add_argument("-name", default="*")
        parser.add_argument("-type", choices=["f", "d"])
        options = parser.parse_args(args)

        wanted_type = {"f": Path.is_file, "d": Path.is_dir, None: Path.exists}[options.type]
        return "\n".join(
            self._name(path)
            for path in self._walk(self._existing(options.path))
            if fnmatch.fnmatch(path.name, options.name) and wanted_type(path)
        )
