"""LLM access for the agent: Groq (llama-3.3-70b) first, Ollama as local fallback, or none.

The LLM is only used for LANGUAGE: proposing the order of a plan, writing the auditor briefing
and replying to citizens. It never decides money: every amount and every approval rule is
deterministic Python, and every LLM output is validated or has a template fallback.

Environment (.env):
    LLM_PROVIDER = groq (default if GROQ_API_KEY is set) | ollama | none
    GROQ_API_KEY, GROQ_MODEL (default llama-3.3-70b-versatile)
    OLLAMA_MODEL (default llama3.1), OLLAMA_BASE_URL (default http://localhost:11434)
"""
import os

from dotenv import load_dotenv

load_dotenv()


def get_llm():
    """Return a LangChain chat model, or None when no LLM is configured / available."""
    provider = os.getenv("LLM_PROVIDER", "").lower() or ("groq" if os.getenv("GROQ_API_KEY") else "none")
    try:
        if provider == "groq":
            from langchain_groq import ChatGroq

            primary = ChatGroq(model=os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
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
