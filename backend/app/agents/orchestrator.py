"""
AI Orchestrator built with LangGraph.

Graph flow:

    START -> retrieve_memory -> retrieve_documents -> build_context -> END

The graph assembles the list of chat messages. `stream_reply` then gives that list
to Ollama and streams the answer, running tools when the model asks for them.

Choosing a tool and answering happen in the same call on purpose. Asking the model
first, and then again for the answer, made it write every reply twice. On a laptop
without a graphics card that is minutes of waiting before the first word.
"""

from typing import AsyncGenerator, List, Optional, TypedDict

from langgraph.graph import END, START, StateGraph

from app.llm.ollama_client import get_ollama_client
from app.memory.memory_service import MemoryService
from app.prompts.system_prompts import SYSTEM_PROMPT, build_user_prompt
from app.rag.ingestion_service import IngestionService
from app.tools.registry import get_tool_registry
from app.utils.exceptions import UpstreamServiceError
from app.utils.logger import get_logger

logger = get_logger(__name__)

MAX_TOOL_ROUNDS = 3


class OrchestratorState(TypedDict, total=False):
    user_id: str
    user_message: str
    history: List[dict]              # prior turns as {"role", "content"}
    use_memory: bool
    use_rag: bool
    document_ids: List[str]

    memory_snippets: List[str]
    document_snippets: List[str]
    final_messages: List[dict]       # the fully assembled message list ready for generation


async def _retrieve_memory(state: OrchestratorState) -> OrchestratorState:
    if not state.get("use_memory", True):
        state["memory_snippets"] = []
        return state

    memory_service = MemoryService()
    snippets = await memory_service.retrieve_relevant_memories(
        user_id=state["user_id"], query=state["user_message"], k=4
    )
    state["memory_snippets"] = snippets
    return state


async def _retrieve_documents(state: OrchestratorState) -> OrchestratorState:
    if not state.get("use_rag", True):
        state["document_snippets"] = []
        return state

    ingestion_service = IngestionService()
    snippets = await ingestion_service.retrieve_context(
        query=state["user_message"],
        user_id=state["user_id"],
        document_ids=state.get("document_ids", []),
        k=4,
    )
    state["document_snippets"] = snippets
    return state


def _build_context(state: OrchestratorState) -> OrchestratorState:
    user_prompt = build_user_prompt(
        state["user_message"],
        memory_snippets=state.get("memory_snippets"),
        document_snippets=state.get("document_snippets"),
    )
    state["final_messages"] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        *state.get("history", []),
        {"role": "user", "content": user_prompt},
    ]
    return state


def _build_graph():
    graph = StateGraph(OrchestratorState)

    graph.add_node("retrieve_memory", _retrieve_memory)
    graph.add_node("retrieve_documents", _retrieve_documents)
    graph.add_node("build_context", _build_context)

    graph.add_edge(START, "retrieve_memory")
    graph.add_edge("retrieve_memory", "retrieve_documents")
    graph.add_edge("retrieve_documents", "build_context")
    graph.add_edge("build_context", END)

    return graph.compile()


_compiled_graph = None


def get_orchestrator_graph():
    global _compiled_graph
    if _compiled_graph is None:
        _compiled_graph = _build_graph()
    return _compiled_graph


async def build_generation_messages(
    user_id: str,
    user_message: str,
    history: List[dict],
    use_memory: bool = True,
    use_rag: bool = True,
    document_ids: Optional[List[str]] = None,
) -> List[dict]:
    """Run the orchestrator graph and return the message list ready for `stream_reply`."""
    graph = get_orchestrator_graph()

    initial_state: OrchestratorState = {
        "user_id": user_id,
        "user_message": user_message,
        "history": history,
        "use_memory": use_memory,
        "use_rag": use_rag,
        "document_ids": document_ids or [],
    }

    final_state = await graph.ainvoke(initial_state)
    return final_state["final_messages"]


async def stream_reply(model: str, messages: List[dict]) -> AsyncGenerator[str, None]:
    """Stream the model's answer, running any tools it asks for on the way."""
    registry = get_tool_registry()
    ollama = get_ollama_client()
    messages = list(messages)

    for tool_round in range(MAX_TOOL_ROUNDS + 1):
        # After the last round the model is offered no tools, so it has to answer.
        tools = registry.function_definitions() if tool_round < MAX_TOOL_ROUNDS else None
        text = ""
        tool_calls: List[dict] = []

        async for part in ollama.stream_chat(model=model, messages=messages, tools=tools):
            tool_calls += part.get("tool_calls") or []
            if part.get("content"):
                text += part["content"]
                yield part["content"]

        if not tool_calls:
            return

        messages.append({"role": "assistant", "content": text, "tool_calls": tool_calls})
        for call in tool_calls:
            function = call.get("function", {})
            name = function.get("name")
            arguments = function.get("arguments") or {}
            logger.info("orchestrator.tool_call", tool=name, arguments=arguments)
            result = await registry.invoke(name, arguments)
            messages.append({"role": "tool", "content": result, "tool_name": name})


async def warm_up(model: str) -> None:
    """Load the model and let it read the fixed instructions, so the first message is not slow."""
    try:
        await get_ollama_client().chat(
            model=model,
            messages=[{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": "hi"}],
            tools=get_tool_registry().function_definitions(),
            max_tokens=1,
        )
        logger.info("orchestrator.warmed_up", model=model)
    except UpstreamServiceError:
        pass  # already logged; Ollama may simply not be running yet
