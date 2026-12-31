"""
Git repository reader tool.

Read-only: only a fixed allow-list of git subcommands and options can be run,
and only against repositories that live inside the sandboxed upload root. No
push/commit/checkout/reset — this tool inspects history, it never mutates it.

The options need a list of their own because git has some that write files
(--output), read files outside the repository (--no-index) or delete branches (-D).
"""

import asyncio
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List

from app.config import get_settings
from app.tools.base import BaseTool
from app.tools.paths import resolve_inside
from app.utils.exceptions import ForbiddenError

ALLOWED_SUBCOMMANDS = {"log", "show", "diff", "status", "branch"}
ALLOWED_OPTIONS = {
    "-a", "-n", "-p", "-r", "-s", "-v", "-vv",
    "--all", "--cached", "--decorate", "--graph", "--list", "--merges", "--name-only",
    "--name-status", "--no-merges", "--oneline", "--patch", "--reverse", "--short",
    "--shortstat", "--staged", "--stat",
}
ALLOWED_OPTIONS_WITH_VALUE = ("--author=", "--grep=", "--max-count=", "--since=", "--until=")

# A repository's own settings can name programs for git to start. Switch those off.
SAFE_CONFIG = [
    "-c", "core.fsmonitor=false",
    "-c", f"core.hooksPath={os.devnull}",
    "-c", "log.showSignature=false",
]
EXECUTION_TIMEOUT_SECONDS = 10
MAX_OUTPUT_CHARS = 4000


class GitReaderTool(BaseTool):
    name = "git_repository_reader"
    description = (
        "Run a read-only git command (log, show, diff, status, branch) against a repository "
        "inside the user's sandboxed upload directory. Cannot modify the repository."
    )

    def __init__(self) -> None:
        self._root = Path(get_settings().upload_dir).resolve()

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "repo_relative_path": {
                    "type": "string",
                    "description": "Path to the git repo, relative to the sandbox root.",
                },
                "subcommand": {
                    "type": "string",
                    "enum": sorted(ALLOWED_SUBCOMMANDS),
                    "description": "Read-only git subcommand to run.",
                },
                "args": {
                    "type": "string",
                    "description": "Extra arguments to pass, e.g. '-n 5' for log.",
                    "default": "",
                },
            },
            "required": ["repo_relative_path", "subcommand"],
        }

    @staticmethod
    def _check_args(repo_path: Path, subcommand: str, args: List[str]) -> None:
        for arg in args:
            if arg == "--" or re.fullmatch(r"-\d+", arg):
                continue
            if arg.startswith("-"):
                if arg not in ALLOWED_OPTIONS and not arg.startswith(ALLOWED_OPTIONS_WITH_VALUE):
                    raise ForbiddenError(f"Git option '{arg}' is not allowed.")
            elif subcommand == "branch":
                raise ForbiddenError("Branches can only be listed.")
            else:
                resolve_inside(repo_path, arg)  # a revision or a path

    async def run(self, repo_relative_path: str, subcommand: str, args: str = "") -> str:
        if subcommand not in ALLOWED_SUBCOMMANDS:
            return f"Subcommand '{subcommand}' is not allowed. Allowed: {sorted(ALLOWED_SUBCOMMANDS)}"

        repo_path = resolve_inside(self._root, repo_relative_path)
        # A `.git` file, unlike a folder, can point to a repository somewhere else.
        if not (repo_path / ".git").is_dir():
            return f"'{repo_relative_path}' is not a git repository."

        extra_args = args.split()
        self._check_args(repo_path, subcommand, extra_args)

        command = ["git", "-C", str(repo_path), "--no-pager", *SAFE_CONFIG, subcommand]
        if subcommand in {"log", "show", "diff"}:
            command += ["--no-ext-diff", "--no-textconv"]
        command += extra_args

        try:
            # In a thread, because the event loop uvicorn uses with --reload on Windows
            # cannot start processes.
            result = await asyncio.to_thread(
                subprocess.run,
                command,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=EXECUTION_TIMEOUT_SECONDS,
                env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
            )
        except subprocess.TimeoutExpired:
            return "Git command timed out."
        except FileNotFoundError:
            return "Git is not installed on this computer."

        output = result.stdout.decode(errors="ignore") + result.stderr.decode(errors="ignore")
        return output[:MAX_OUTPUT_CHARS] or "(no output)"
