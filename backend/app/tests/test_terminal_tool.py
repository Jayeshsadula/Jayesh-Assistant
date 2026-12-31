"""Unit tests for app.tools.terminal_tool — verifies the sandbox rejects unsafe input."""

import pytest

from app.tools import terminal_tool
from app.tools.terminal_tool import TerminalTool


@pytest.fixture
def tool():
    return TerminalTool()


@pytest.fixture
def uploads(tool, tmp_path):
    """An upload folder with a few files, and a private file just outside it."""
    (tmp_path / "private.txt").write_text("TOP-SECRET", encoding="utf-8")
    root = tmp_path / "uploads"
    (root / "reports").mkdir(parents=True)
    (root / "notes.txt").write_text("one\ntwo\nThree\n", encoding="utf-8")
    (root / "reports" / "q1.txt").write_text("two sales\n", encoding="utf-8")
    (root / "scan.pdf").write_bytes(b"%PDF\0")
    tool._root = root.resolve()
    return root


@pytest.mark.asyncio
async def test_allows_whitelisted_command(tool):
    result = await tool.run(command="echo hello")
    assert "hello" in result


@pytest.mark.asyncio
async def test_rejects_pipe(tool):
    result = await tool.run(command="ls | rm -rf /")
    assert "rejected" in result.lower()


@pytest.mark.asyncio
async def test_rejects_redirect(tool):
    result = await tool.run(command="echo hi > /etc/passwd")
    assert "rejected" in result.lower()


@pytest.mark.asyncio
async def test_rejects_command_chaining(tool):
    result = await tool.run(command="ls; rm -rf /")
    assert "rejected" in result.lower()


@pytest.mark.asyncio
async def test_rejects_non_whitelisted_binary(tool):
    result = await tool.run(command="curl http://evil.example.com")
    assert "rejected" in result.lower()


@pytest.mark.asyncio
async def test_rejects_empty_command(tool):
    result = await tool.run(command="   ")
    assert "empty" in result.lower()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "command, expected",
    [
        ("ls", "notes.txt\nreports/\nscan.pdf"),
        ("ls reports", "q1.txt"),
        ("cat notes.txt", "one\ntwo\nThree\n"),
        ("head -n 1 notes.txt", "one"),
        ("head -1 notes.txt", "one"),
        ("tail -n 2 notes.txt", "two\nThree"),
        ("wc -l notes.txt", "3 lines"),
        ("grep -i three notes.txt", "notes.txt:3:Three"),
        ("grep two", "notes.txt:2:two\nreports/q1.txt:1:two sales"),
        ("find . -name '*.txt' -type f", "notes.txt\nreports/q1.txt"),
        ("find", "notes.txt\nreports/\nreports/q1.txt\nscan.pdf"),
        ("pwd", "."),
    ],
)
async def test_reads_uploaded_files(tool, uploads, command, expected):
    assert await tool.run(command=command) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "command",
    [
        "cat ../private.txt",
        "cat reports/../../private.txt",
        "cat '..\\private.txt'",
        "cat /etc/passwd",
        "cat C:/Windows/win.ini",
        "head ../private.txt",
        "tail -n 5 ../private.txt",
        "wc ../private.txt",
        "ls ..",
        "ls //server/share",
        "grep TOP ..",
        "find .. -name private.txt",
    ],
)
async def test_cannot_leave_the_upload_folder(tool, uploads, command):
    result = await tool.run(command=command)
    assert result.startswith("Command rejected")
    assert "TOP-SECRET" not in result


@pytest.mark.asyncio
@pytest.mark.parametrize("command", ["find . -delete", "find . -exec rm {} +", "find . -fprint out.txt", "ls --help"])
async def test_refuses_options_that_are_not_listed(tool, uploads, command):
    assert (await tool.run(command=command)).startswith("Command rejected")
    assert sorted(path.name for path in uploads.iterdir()) == ["notes.txt", "reports", "scan.pdf"]


@pytest.mark.asyncio
async def test_links_cannot_lead_outside(tool, uploads):
    try:
        (uploads / "link").symlink_to(uploads.parent, target_is_directory=True)
    except OSError:  # a Windows account without that right can still make a junction
        pytest.importorskip("_winapi").CreateJunction(str(uploads.parent), str(uploads / "link"))
    assert (await tool.run(command="cat link/private.txt")).startswith("Command rejected")
    assert "private" not in await tool.run(command="find")


@pytest.mark.asyncio
async def test_points_to_the_document_reader_for_other_files(tool, uploads):
    assert "document_reader" in await tool.run(command="cat scan.pdf")


@pytest.mark.asyncio
async def test_says_so_when_a_file_is_too_large(tool, uploads, monkeypatch):
    monkeypatch.setattr(terminal_tool, "MAX_FILE_BYTES", 5)
    for command in ("tail notes.txt", "wc notes.txt", "grep two"):
        assert "too large" in await tool.run(command=command)
