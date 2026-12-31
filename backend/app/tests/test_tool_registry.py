"""Unit tests for app.tools.registry — which tools the model is offered."""

from types import SimpleNamespace

import pytest

from app.config import Settings
from app.tools import registry
from app.tools.registry import ToolRegistry


@pytest.fixture
def build(monkeypatch):
    monkeypatch.setattr("app.tools.document_reader_tool.get_database", lambda: None)

    def _build(python_tool_enabled):
        monkeypatch.setattr(registry, "get_settings", lambda: SimpleNamespace(python_tool_enabled=python_tool_enabled))
        return ToolRegistry()

    return _build


def test_python_tool_is_off_by_default():
    assert Settings.model_fields["python_tool_enabled"].default is False


def test_model_is_only_offered_the_python_tool_when_it_is_on(build):
    off = {tool.name for tool in build(False).all_tools()}
    on = {tool.name for tool in build(True).all_tools()}
    assert len(off) == 6
    assert on - off == {"python_execution"}


@pytest.mark.asyncio
async def test_blocked_path_is_reported_to_the_model(build):
    result = await build(False).invoke("folder_explorer", {"relative_path": "../.."})
    assert result.startswith("Error: Access outside")
