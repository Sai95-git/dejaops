"""Thin Groq wrapper. Retries transient errors and turns everything else into one LLMError."""

import re
import time

from groq import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    Groq,
    InternalServerError,
    RateLimitError,
)


class LLMError(RuntimeError):
    """The model could not answer. The message is safe to show to the user."""


_THINK_TAGS = re.compile(r"<think>.*?</think>", re.DOTALL)  # qwen3 prints its reasoning inline


class GroqLLM:
    def __init__(self, api_key: str, model: str, retries: int = 5):
        self.model = model
        self.retries = retries
        self._client = Groq(api_key=api_key, timeout=45.0, max_retries=0)

    def chat(self, messages: list[dict], temperature: float = 0.4, max_tokens: int = 2048) -> str:
        last_problem = "unknown error"
        for attempt in range(self.retries):
            try:
                response = self._client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    temperature=temperature,
                    max_completion_tokens=max_tokens,
                )
                text = _THINK_TAGS.sub("", response.choices[0].message.content or "").strip()
                if text:
                    return text
                last_problem = "the model returned an empty answer"
            except RateLimitError as exc:
                last_problem = "RateLimitError (temporary)"
                if attempt < self.retries - 1:
                    time.sleep(self._retry_after(exc))  # free tier: wait as long as Groq asks
                    continue
            except (APIConnectionError, APITimeoutError, InternalServerError) as exc:
                last_problem = f"{type(exc).__name__} (temporary)"
            except APIStatusError as exc:  # 400/401/403/404: retrying will not help
                raise LLMError(self._explain(exc)) from exc
            if attempt < self.retries - 1:
                time.sleep(2**attempt)  # 1s, 2s
        raise LLMError(f"Groq did not answer after {self.retries} tries: {last_problem}.")

    @staticmethod
    def _retry_after(exc: RateLimitError) -> float:
        try:
            wait = float(exc.response.headers.get("retry-after", ""))
        except (AttributeError, TypeError, ValueError):
            wait = 5.0
        return min(max(wait, 2.0) + 1.0, 60.0)

    def _explain(self, exc: APIStatusError) -> str:
        if exc.status_code in (401, 403):
            return "Groq rejected the API key. Check GROQ_API_KEY in your .env file."
        if exc.status_code == 404:
            return f"Groq does not know the model '{self.model}'. Check GROQ_MODEL."
        return f"Groq rejected the request (HTTP {exc.status_code}): {exc.message}"
