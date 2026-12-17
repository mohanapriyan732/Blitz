"""Live provider smoke tests.

Skipped unless the matching API key is configured. Secrets are never printed.
Run explicitly with: pytest -m smoke
"""

import os

import httpx
import pytest

from app.llm import ChatMessage, LLMRequest
from app.llm.gemini import GeminiProvider
from app.llm.groq import GroqProvider

pytestmark = pytest.mark.smoke


@pytest.mark.skipif(not os.getenv("GEMINI_API_KEY"), reason="GEMINI_API_KEY not configured")
async def test_gemini_live():
    async with httpx.AsyncClient() as client:
        provider = GeminiProvider(
            api_key=os.environ["GEMINI_API_KEY"],
            model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
            client=client,
            base_url=os.getenv(
                "GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta"
            ),
            timeout_seconds=30,
        )
        response = await provider.generate(
            LLMRequest(
                messages=[ChatMessage(role="user", content="Reply with the single word OK.")],
                max_output_tokens=8,
            )
        )
    assert response.text.strip()


@pytest.mark.skipif(not os.getenv("GROQ_API_KEY"), reason="GROQ_API_KEY not configured")
async def test_groq_live():
    async with httpx.AsyncClient() as client:
        provider = GroqProvider(
            api_key=os.environ["GROQ_API_KEY"],
            model=os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
            client=client,
            base_url=os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
            timeout_seconds=30,
        )
        response = await provider.generate(
            LLMRequest(
                messages=[ChatMessage(role="user", content="Reply with the single word OK.")],
                max_output_tokens=8,
            )
        )
    assert response.text.strip()
