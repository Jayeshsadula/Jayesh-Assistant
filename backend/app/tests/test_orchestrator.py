"""
Unit tests for app.agents.orchestrator.

Regression tests for a real problem: replies took minutes, because the model was
asked twice per message and the system prompt changed every time.
"""

import pytest

from app.agents import orchestrator
from app.agents.orchestrator import MAX_TOOL_ROUNDS, stream_reply
from app.prompts.system_prompts import SYSTEM_PROMPT
from app.tools.registry import ToolRegistry
from app.utils.exceptions import UpstreamServiceError

QUESTION = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": "a question"}]


class FakeOllama:
    """Gives the prepared replies in order and records what it was sent."""

    def __init__(self, *replies):
        self._replies = list(replies)
        self.calls = []

    async def stream_chat(self, model, messages, tools=None):
        self.calls.append({"messages": list(messages), "tools": tools})
        for part in self._replies.pop(0):
            yield part

    async def chat(self, **kwargs):
        raise UpstreamServiceError("Ollama is not running")


def use_tool(name, **arguments):
    return [{"content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]}]


@pytest.fixture
def ask(monkeypatch):
    monkeypatch.setattr("app.tools.document_reader_tool.get_database", lambda: None)
    registry = ToolRegistry()
    monkeypatch.setattr(orchestrator, "get_tool_registry", lambda: registry)

    async def _ask(ollama):
        monkeypatch.setattr(orchestrator, "get_ollama_client", lambda: ollama)
        return [token async for token in stream_reply("some-model", QUESTION)]

    return _ask


@pytest.mark.asyncio
async def test_a_plain_answer_takes_one_call_and_is_streamed(ask):
    ollama = FakeOllama([{"content": "Hel"}, {"content": "lo"}, {"content": ""}])
    assert await ask(ollama) == ["Hel", "lo"]
    assert len(ollama.calls) == 1


@pytest.mark.asyncio
async def test_tool_result_is_given_back_to_the_model(ask):
    ollama = FakeOllama(use_tool("calculator", expression="12 * 12"), [{"content": "It is 144."}])
    assert await ask(ollama) == ["It is 144."]

    first, second = ollama.calls
    assert second["messages"][: len(QUESTION)] == first["messages"]  # so Ollama can reuse what it has read
    assert second["messages"][-1] == {"role": "tool", "content": "144", "tool_name": "calculator"}


@pytest.mark.asyncio
async def test_model_has_to_answer_after_the_last_tool_round(ask):
    ollama = FakeOllama(*[use_tool("calculator", expression="1 + 1")] * MAX_TOOL_ROUNDS, [{"content": "Done."}])
    assert await ask(ollama) == ["Done."]
    assert [bool(call["tools"]) for call in ollama.calls] == [True] * MAX_TOOL_ROUNDS + [False]


def test_retrieved_text_goes_with_the_message_and_not_in_the_system_prompt():
    history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "Hello!"}]
    plain = orchestrator._build_context({"user_message": "What do I like?", "history": history})["final_messages"]
    with_notes = orchestrator._build_context(
        {
            "user_message": "What do I like?",
            "history": history,
            "memory_snippets": ["Likes tea"],
            "document_snippets": ["Tea is a drink."],
        }
    )["final_messages"]

    assert plain[-1] == {"role": "user", "content": "What do I like?"}
    assert with_notes[:-1] == plain[:-1]
    for text in ("Likes tea", "Tea is a drink.", "What do I like?"):
        assert text in with_notes[-1]["content"]


@pytest.mark.asyncio
async def test_warm_up_does_not_stop_the_app_when_ollama_is_not_running(ask, monkeypatch):
    monkeypatch.setattr(orchestrator, "get_ollama_client", lambda: FakeOllama())
    await orchestrator.warm_up("some-model")
