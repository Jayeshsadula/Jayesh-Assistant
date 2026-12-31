"""Central tool registry used by the orchestrator to discover and invoke tools."""

from typing import Dict, List

from app.config import get_settings
from app.tools.base import BaseTool
from app.tools.calculator_tool import CalculatorTool
from app.tools.document_reader_tool import DocumentReaderTool
from app.tools.file_search_tool import FileSearchTool
from app.tools.folder_explorer_tool import FolderExplorerTool
from app.tools.git_reader_tool import GitReaderTool
from app.tools.python_execution_tool import PythonExecutionTool
from app.tools.terminal_tool import TerminalTool
from app.utils.exceptions import AppError


class ToolRegistry:
    def __init__(self) -> None:
        tools: List[BaseTool] = [
            CalculatorTool(),
            FileSearchTool(),
            DocumentReaderTool(),
            FolderExplorerTool(),
            GitReaderTool(),
            TerminalTool(),
        ]
        # Runs code written by the model, so it has to be switched on deliberately.
        if get_settings().python_tool_enabled:
            tools.append(PythonExecutionTool())
        self._tools: Dict[str, BaseTool] = {tool.name: tool for tool in tools}

    def get(self, name: str) -> BaseTool | None:
        return self._tools.get(name)

    def all_tools(self) -> List[BaseTool]:
        return list(self._tools.values())

    def function_definitions(self) -> List[dict]:
        return [tool.to_function_definition() for tool in self._tools.values()]

    async def invoke(self, name: str, arguments: dict) -> str:
        tool = self.get(name)
        if tool is None:
            return f"Error: tool '{name}' is not registered."
        try:
            return await tool.run(**arguments)
        except TypeError as exc:
            return f"Error: invalid arguments for tool '{name}': {exc}"
        except AppError as exc:
            # For example a path outside the upload folder. Tell the model; don't fail the chat.
            return f"Error: {exc.message}"


_registry: ToolRegistry | None = None


def get_tool_registry() -> ToolRegistry:
    global _registry
    if _registry is None:
        _registry = ToolRegistry()
    return _registry
