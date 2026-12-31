"""Unit tests for app.tools.python_execution_tool — code must only ever run inside Docker."""

import subprocess

import pytest

from app.tools import python_execution_tool
from app.tools.python_execution_tool import IMAGE, MAX_OUTPUT_CHARS, PythonExecutionTool, build_docker_command


@pytest.fixture
def tool():
    return PythonExecutionTool()


@pytest.fixture
def fake_run(monkeypatch):
    """Record every process the tool tries to start, and answer in Docker's place."""
    calls = []

    def set_answer(answer):
        def run(command, **kwargs):
            calls.append((command, kwargs))
            if isinstance(answer, Exception) and len(calls) == 1:
                raise answer
            return answer

        monkeypatch.setattr(python_execution_tool.subprocess, "run", run)
        return calls

    return set_answer


def test_container_is_locked_down():
    command = build_docker_command("some-name")
    for option, value in {
        "--network": "none",
        "--user": "65534:65534",
        "--cap-drop": "ALL",
        "--security-opt": "no-new-privileges",
        "--memory": "256m",
        "--pids-limit": "64",
        "--pull": "never",
    }.items():
        assert command[command.index(option) + 1] == value
    assert "--read-only" in command

    opens_the_host = {"-v", "--volume", "--mount", "--privileged", "-e", "--env", "--env-file", "--device"}
    assert not opens_the_host & set(command)


@pytest.mark.asyncio
async def test_code_is_only_given_to_docker(tool, fake_run):
    calls = fake_run(subprocess.CompletedProcess([], 0, stdout="42\n", stderr=""))
    assert await tool.run(code="print(6 * 7)") == "42\n"

    [(command, kwargs)] = calls
    assert command[0] == "docker"
    assert kwargs["input"] == "print(6 * 7)"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answer",
    [
        FileNotFoundError("docker"),
        subprocess.CompletedProcess([], 1, stdout="", stderr="cannot connect to the Docker daemon"),
    ],
    ids=["docker not installed", "docker not running"],
)
async def test_never_falls_back_to_the_host(tool, fake_run, answer):
    calls = fake_run(answer)
    assert "Docker" in await tool.run(code="print(6 * 7)")
    assert [command[0] for command, _ in calls] == ["docker"]


@pytest.mark.asyncio
async def test_timeout_stops_the_container(tool, fake_run):
    calls = fake_run(subprocess.TimeoutExpired("docker", 15))
    assert "stopped" in await tool.run(code="while True: pass")

    started, stopped = calls[0][0], calls[1][0]
    assert stopped == ["docker", "kill", started[started.index("--name") + 1]]


# ---------------- With a real container ----------------


def _docker_ready() -> bool:
    try:
        return subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, timeout=10).returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


needs_docker = pytest.mark.skipif(not _docker_ready(), reason=f"needs Docker running and the {IMAGE} image")


@needs_docker
@pytest.mark.asyncio
async def test_real_container_runs_code(tool):
    assert await tool.run(code="print(6 * 7)") == "42\n"


@needs_docker
@pytest.mark.asyncio
async def test_real_container_has_no_network(tool):
    result = await tool.run(code="import socket; socket.create_connection(('1.1.1.1', 53), timeout=3)")
    assert "Network is unreachable" in result


@needs_docker
@pytest.mark.asyncio
async def test_real_container_cannot_write(tool):
    assert "Read-only file system" in await tool.run(code="open('/stolen.txt', 'w')")


@needs_docker
@pytest.mark.asyncio
async def test_real_container_cuts_endless_output(tool):
    assert len(await tool.run(code="while True: print('x' * 1000)")) <= MAX_OUTPUT_CHARS
