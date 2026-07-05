from typing import Any, Dict

from langchain_core.prompts import ChatPromptTemplate

from app.core.config import settings
from app.services.llm_provider import LLMProviderService


class LLMFallbackError(RuntimeError):
    """Raised when the LLM provider returned heuristic fallback output instead of a real model response."""


def has_chat_provider() -> bool:
    return bool(settings.OPENAI_API_KEY or settings.GEMINI_API_KEY or settings.ANTHROPIC_API_KEY)


def invoke_prompt_template(prompt: ChatPromptTemplate, variables: Dict[str, Any]) -> str:
    """Render a LangChain prompt and run it through the unified LLM provider with fallbacks."""
    messages = prompt.format_messages(**variables)
    system_parts: list[str] = []
    user_parts: list[str] = []

    for message in messages:
        role = getattr(message, "type", "human")
        if role == "system":
            system_parts.append(message.content)
        else:
            user_parts.append(message.content)

    system_prompt = "\n\n".join(system_parts).strip()
    user_prompt = "\n\n".join(user_parts).strip()
    result = LLMProviderService.generate_response(system_prompt, user_prompt)
    if result.get("fallback_mode"):
        raise LLMFallbackError("LLM unavailable; use metadata-based fallback content")
    return result["answer"]
