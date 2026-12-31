"""Unit tests for app.tools.git_reader_tool — read-only, and only inside the upload folder."""

import shutil
import subprocess

import pytest

from app.tools.git_reader_tool import GitReaderTool
from app.utils.exceptions import ForbiddenError

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


@pytest.fixture
def tool():
    return GitReaderTool()


@pytest.fixture
def repo(tool, tmp_path):
    """A repository with one commit in the upload folder, and a private file outside it."""
    (tmp_path / "private.txt").write_text("TOP-SECRET", encoding="utf-8")
    path = tmp_path / "uploads" / "project"
    path.mkdir(parents=True)

    def git(*args):
        settings = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "-C", str(path), *settings, *args], check=True, capture_output=True)

    git("init")
    (path / "a.txt").write_text("hello\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-m", "first commit")
    tool._root = (tmp_path / "uploads").resolve()
    return path


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "subcommand, args, expected",
    [
        ("log", "-n 1 --oneline", "first commit"),
        ("log", "-1 --stat", "a.txt"),
        ("show", "HEAD", "+hello"),
        ("show", "HEAD:a.txt", "hello"),
        ("log", "HEAD..HEAD", "(no output)"),
        ("diff", "HEAD -- a.txt", "(no output)"),
        ("status", "--short", "(no output)"),
        ("branch", "-a", "*"),
    ],
)
async def test_reads_history(tool, repo, subcommand, args, expected):
    assert expected in await tool.run(repo_relative_path="project", subcommand=subcommand, args=args)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "subcommand, args",
    [
        ("diff", "--no-index a.txt ../../private.txt"),
        ("diff", "a.txt ../../private.txt"),
        ("log", "--output=../../stolen.txt"),
        ("show", "--ext-diff HEAD"),
        ("branch", "-D main"),
        ("branch", "new-branch"),
    ],
)
async def test_refuses_to_write_or_leave_the_repository(tool, repo, subcommand, args):
    with pytest.raises(ForbiddenError):
        await tool.run(repo_relative_path="project", subcommand=subcommand, args=args)
    assert not (repo.parent.parent / "stolen.txt").exists()


@pytest.mark.asyncio
async def test_refuses_repositories_outside_the_upload_folder(tool, repo):
    with pytest.raises(ForbiddenError):
        await tool.run(repo_relative_path="../..", subcommand="log")

    pointer = repo.parent / "pointer"
    pointer.mkdir()
    (pointer / ".git").write_text(f"gitdir: {repo / '.git'}", encoding="utf-8")
    assert "not a git repository" in await tool.run(repo_relative_path="pointer", subcommand="log")
