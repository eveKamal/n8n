"""Anthropic Claude client — shared by all agents."""
import os
import anthropic


MODEL = "claude-opus-4-6"


def ask(system: str, user: str, max_tokens: int = 4096) -> str:
    """Single-turn Claude call. Returns text response."""
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    message = client.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    return message.content[0].text


def ask_with_history(system: str, messages: list, max_tokens: int = 4096) -> str:
    """Multi-turn Claude call. messages = list of {role, content} dicts."""
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    response = client.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        system=system,
        messages=messages,
    )
    return response.content[0].text
