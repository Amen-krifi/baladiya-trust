"""LLM access for the agent: Groq (openai/gpt-oss-120b) first, Ollama as local fallback, or none.

The LLM is only used for LANGUAGE: proposing the order of a plan, writing the auditor briefing
and replying to citizens. It never decides money: every amount and every approval rule is
deterministic Python, and every LLM output is validated or has a template fallback.

Environment (.env):
    LLM_PROVIDER = groq (default if GROQ_API_KEY is set) | ollama | none
    GROQ_API_KEY, GROQ_MODEL (default openai/gpt-oss-120b)
    OLLAMA_MODEL (default llama3.1), OLLAMA_BASE_URL (default http://localhost:11434)
"""
import os

from dotenv import load_dotenv

load_dotenv()


def _groq_key_set() -> bool:
    """True only for a real key: an empty value or the .env.example placeholder counts as no key."""
    key = os.getenv("GROQ_API_KEY", "").strip()
    return bool(key) and not key.lower().startswith(("replace-with", "changeme", "your-"))


def configured_provider() -> str:
    """'groq', 'ollama' or 'none'. Groq needs a real key; without one the agent runs offline (templates)."""
    provider = os.getenv("LLM_PROVIDER", "").strip().lower() or ("groq" if _groq_key_set() else "none")
    if provider == "groq" and not _groq_key_set():
        return "none"
    return provider if provider in ("groq", "ollama") else "none"


def get_llm():
    """Return a LangChain chat model, or None when no LLM is configured / available."""
    provider = configured_provider()
    try:
        if provider == "groq":
            from langchain_groq import ChatGroq

            primary = ChatGroq(model=os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
                               temperature=0, timeout=30, max_retries=1)
            try:  # if Groq fails at call time (rate limit, network), try the local Ollama model
                from langchain_ollama import ChatOllama

                backup = ChatOllama(model=os.getenv("OLLAMA_MODEL", "llama3.1"), temperature=0,
                                    base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"))
                return primary.with_fallbacks([backup])
            except Exception:
                return primary
        if provider == "ollama":
            from langchain_ollama import ChatOllama

            return ChatOllama(model=os.getenv("OLLAMA_MODEL", "llama3.1"), temperature=0,
                              base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"))
    except Exception:  # library missing or blocked: run without LLM
        return None
    return None


async def ask(llm, prompt: str) -> str | None:
    """Send one prompt; return the text, or None if there is no LLM or the call failed."""
    if llm is None:
        return None
    try:
        reply = await llm.ainvoke(prompt)
        text = getattr(reply, "content", reply)
        return text.strip() if isinstance(text, str) and text.strip() else None
    except Exception:
        return None
