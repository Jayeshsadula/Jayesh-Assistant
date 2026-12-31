"""
Python execution tool. Off by default.

Code written by a language model is untrusted: a prompt, or text inside an
uploaded document, can steer it. Running it in a separate process, even with
`python -I`, does not stop it from reading files, writing files or using the
network, so this tool never runs code directly on the host.

With PYTHON_TOOL_ENABLED=true, each snippet runs in a new Docker container with:
  * no network, and no folders or environment variables from the host
  * a read-only file system and an unprivileged user
  * limits on time, output, memory, CPU and number of processes

If Docker is not available the tool says so. It never falls back to the host.
"""

import asyncio
import contextlib
import subprocess
import uuid
from typing import Any, Dict, List

from app.tools.base import BaseTool
from app.utils.logger import get_logger

logger = get_logger(__name__)

IMAGE = "python:3.12-slim"
EXECUTION_TIMEOUT_SECONDS = 15  # includes starting the container
MAX_OUTPUT_CHARS = 4000


def build_docker_command(container_name: str) -> List[str]:
    return [
        "docker", "run", "--rm", "--interactive",
        "--name", container_name,
        "--pull", "never",
        "--network", "none",
        "--read-only",
        "--tmpfs", "/tmp:size=16m",
        "--user", "65534:65534",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--memory", "256m", "--memory-swap", "256m",
        "--cpus", "1",
        "--pids-limit", "64",
        IMAGE,
        # The snippet arrives on stdin. `head` stops endless output inside the container.
        "sh", "-c", f"python -I - 2>&1 | head -c {MAX_OUTPUT_CHARS}",
    ]


class PythonExecutionTool(BaseTool):
    name = "python_execution"
    description = (
        "Execute a short, self-contained Python snippet and return what it prints. "
        "Use for calculations, data transforms, or quick logic checks. Only the standard "
        "library is available, with no network and no access to the user's files."
    )

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "The Python code to execute. Use print() to produce output.",
                }
            },
            "required": ["code"],
        }

    async def run(self, code: str) -> str:
        # In a thread, because the event loop uvicorn uses with --reload on Windows
        # cannot start processes.
        return await asyncio.to_thread(self._run_in_container, code)

    @staticmethod
    def _run_in_container(code: str) -> str:
        container_name = f"jayesh-assistant-python-{uuid.uuid4().hex}"
        try:
            result = subprocess.run(
                build_docker_command(container_name),
                input=code,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=EXECUTION_TIMEOUT_SECONDS,
            )
        except FileNotFoundError:
            return "The Python tool needs Docker, which is not installed."
        except subprocess.TimeoutExpired:
            # Ending the docker client leaves the container running, so stop that too.
            with contextlib.suppress(subprocess.TimeoutExpired):
                subprocess.run(
                    ["docker", "kill", container_name],
                    capture_output=True,
                    timeout=EXECUTION_TIMEOUT_SECONDS,
                )
            return f"Execution stopped after {EXECUTION_TIMEOUT_SECONDS} seconds."

        # Errors in the snippet are part of its output. A failing exit code is Docker's own.
        if result.returncode != 0:
            logger.error("tool.python_execution_failed", error=result.stderr.strip())
            return (
                "The Python tool could not start its container. Check that Docker is running "
                f"and that the image has been downloaded with: docker pull {IMAGE}"
            )
        return result.stdout or "(no output)"
