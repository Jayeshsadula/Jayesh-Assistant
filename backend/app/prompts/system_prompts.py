"""
System prompt templates.

Keeping these as plain functions (not scattered string literals) makes it
easy to unit test prompt construction and to keep the orchestrator's
context-building logic readable.
"""

from typing import List, Optional

# The same for every message. Ollama keeps what it has already read, so a system prompt
# that changed each time would make it read everything again, tool definitions included.
SYSTEM_PROMPT = (
    "You are JAYESH Assistant, a private, self-hosted AI assistant. "
    "You run entirely on local infrastructure and never send data to third-party APIs. "
    "Be direct, helpful, and honest. If you don't know something, say so instead of guessing. "
    "Keep answers to a few sentences unless the user asks for more detail. "
    "Format responses in Markdown when it improves readability (code blocks, lists, tables). "
    "Use a tool only when the answer depends on the user's files or an exact calculation. "
    "A message may start with notes: facts you remember about the user, or excerpts from their "
    "documents. Use them if they are relevant, and say so when you cite a document."
)


def build_user_prompt(
    user_message: str,
    memory_snippets: Optional[List[str]] = None,
    document_snippets: Optional[List[str]] = None,
) -> str:
    """The user's message, with anything retrieved for it placed in front."""
    notes = []
    if memory_snippets:
        notes.append("What you remember about the user:\n" + "\n".join(f"- {snippet}" for snippet in memory_snippets))
    if document_snippets:
        notes.append("Excerpts from the user's documents:\n" + "\n\n".join(document_snippets))
    if not notes:
        return user_message
    return "\n\n".join([*notes, "The user's message:\n" + user_message])
