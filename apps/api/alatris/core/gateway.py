"""Model gateway: the single seam for every model call.

Modes:
- ``mock`` (default; CI/offline): no network, no keys — deterministic canned
  values from :mod:`alatris.core.gateway_mock`. CI depends on this staying green.
- ``paid`` / ``free``: routes each call to its configured provider
  (:data:`alatris.core.gateway_config.ROUTE_CONFIG`) via an OpenAI-compatible
  client (OpenAI **and** DeepSeek) or Gemini (google-genai). Provider clients are
  built lazily so mock never imports the SDKs or needs a key.

The text/embed/rerank methods are synchronous (they suit the Celery worker path
and brief query-time calls); :meth:`stream` is async for the user-facing answer
route. This is a deliberate, documented deviation from an all-async gateway: it
avoids an async refactor across the sync ingestion pipeline while still giving the
answer route true token streaming. Embeddings go through the gateway in paid mode
but :mod:`alatris.pipeline.embed` keeps its own hashing embedder for mock so the
existing tests stay byte-identical.
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

from tenacity import retry, stop_after_attempt, wait_exponential

from alatris.core import gateway_mock
from alatris.core.config import get_settings
from alatris.core.gateway_config import Route, build_route_config, validate_gateway_config

if TYPE_CHECKING:
    from alatris.core.config import Settings

__all__ = ["Gateway", "RateLimiter", "Route", "get_gateway"]


def _parse_json(raw: str) -> Any | None:
    """Best-effort parse of a model's JSON output (tolerates code fences)."""
    text = raw.strip()
    if text.startswith("```"):
        text = text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None


class RateLimiter:
    """Token-bucket placeholder. ``acquire`` is a no-op that always permits.

    Concurrency is bounded by the gateway's semaphores; this stays for call-site
    compatibility and a future real bucket without signature changes.
    """

    def __init__(self, *, rate: float = 0.0, capacity: int = 0) -> None:
        self.rate = rate
        self.capacity = capacity

    def acquire(self, tokens: int = 1) -> bool:
        """No-op placeholder: always returns ``True``."""
        return True


class Gateway:
    """Dispatches model calls per :data:`Settings.gateway_mode`."""

    def __init__(self, mode: str | None = None) -> None:
        settings = get_settings()
        self.mode = mode or settings.gateway_mode
        self.rate_limiter = RateLimiter()
        cap = max(1, settings.llm_max_concurrency)
        self._sync_sem = threading.Semaphore(cap)
        self._async_sem = asyncio.Semaphore(cap)
        # Per-instance route config: defaults + current env overrides. Built per
        # instance so reset_gateway() (tests / env changes) picks up new values.
        self.routes = build_route_config()
        # Provider clients (lazily built only when a real mode is active).
        self._openai: Any = None
        self._aopenai: Any = None
        self._deepseek: Any = None
        self._adeepseek: Any = None
        self._gemini: Any = None
        if self.mode in ("paid", "free"):
            # Fail fast on a misconfigured real-mode gateway before any call runs.
            validate_gateway_config(settings, self.routes)
            self._init_clients(settings)

    def _init_clients(self, settings: Settings) -> None:
        from openai import AsyncOpenAI, OpenAI

        self._openai = OpenAI(api_key=settings.openai_api_key)
        self._aopenai = AsyncOpenAI(api_key=settings.openai_api_key)
        if settings.deepseek_api_key:
            self._deepseek = OpenAI(
                api_key=settings.deepseek_api_key, base_url=settings.deepseek_base_url
            )
            self._adeepseek = AsyncOpenAI(
                api_key=settings.deepseek_api_key, base_url=settings.deepseek_base_url
            )
        if settings.google_api_key:
            from google import genai

            self._gemini = genai.Client(api_key=settings.google_api_key)

    def _cfg(self, route: Route | str, overrides: dict[str, Any]) -> tuple[Route, dict[str, Any]]:
        resolved = Route(route)
        return resolved, {**self.routes[resolved], **overrides}

    def _sync_oai(self, provider: str) -> Any:
        return self._deepseek if provider == "deepseek" else self._openai

    def _async_oai(self, provider: str) -> Any:
        return self._adeepseek if provider == "deepseek" else self._aopenai

    # -- text completion (sync) ----------------------------------------------
    def complete(self, route: Route | str, system: str, user: str, **overrides: Any) -> str:
        """Return a text completion for ``route`` (deterministic in mock mode)."""
        resolved, cfg = self._cfg(route, overrides)
        if self.mode == "mock":
            return gateway_mock.mock_complete(resolved, user)
        return self._complete_paid(cfg, system, user)

    @retry(wait=wait_exponential(min=1, max=20), stop=stop_after_attempt(5), reraise=True)
    def _complete_paid(self, cfg: dict[str, Any], system: str, user: str) -> str:
        provider = cfg["provider"]
        with self._sync_sem:
            if provider in ("openai", "deepseek"):
                resp = self._sync_oai(provider).chat.completions.create(
                    model=cfg["model"],
                    messages=[
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    max_tokens=cfg.get("max_tokens", 2048),
                    temperature=cfg.get("temperature", 0.0),
                )
                return str(resp.choices[0].message.content or "")
            if provider == "gemini":
                resp = self._gemini.models.generate_content(
                    model=cfg["model"],
                    contents=user,
                    config={
                        "system_instruction": system,
                        "max_output_tokens": cfg.get("max_tokens", 2048),
                        "temperature": cfg.get("temperature", 0.0),
                    },
                )
                return str(resp.text or "")
        raise ValueError(f"unknown provider: {provider!r}")

    def complete_json(self, route: Route | str, system: str, user: str, **overrides: Any) -> Any:
        """Complete and parse JSON. One retry with a stricter instruction on a
        parse miss (cuts paid spend on malformed output); ``{}`` if still invalid.
        """
        if self.mode == "mock":
            return gateway_mock.mock_complete_json(Route(route))
        data = _parse_json(self.complete(route, system, user, **overrides))
        if data is None:
            strict = system + "\nReturn ONLY valid JSON, no prose, no code fence."
            data = _parse_json(self.complete(route, strict, user, **overrides))
        return data if data is not None else {}

    # -- embeddings (sync) ---------------------------------------------------
    def embed(self, texts: list[str], *, input_type: str = "document") -> list[list[float]]:
        """Embed ``texts``; mock returns the hashing-trick vectors."""
        if self.mode == "mock":
            return [gateway_mock.mock_embed(t) for t in texts]
        if not texts:
            return []
        return self._embed_paid(texts)

    @retry(wait=wait_exponential(min=1, max=20), stop=stop_after_attempt(5), reraise=True)
    def _embed_paid(self, texts: list[str]) -> list[list[float]]:
        cfg = self.routes[Route.EMBED]
        # The embeddings API rejects empty strings; substitute a single space so
        # the request never 400s and the result count/order matches ``texts``.
        safe = [t if t.strip() else " " for t in texts]
        with self._sync_sem:
            resp = self._openai.embeddings.create(
                model=cfg["model"], input=safe, dimensions=get_settings().embedding_dim
            )
        return [list(item.embedding) for item in resp.data]

    # -- rerank (sync) -------------------------------------------------------
    def rerank(self, query: str, docs: list[str], *, top_n: int = 8) -> list[int]:
        """Return doc indices best-first. Mock returns identity order."""
        if self.mode == "mock" or not docs:
            return list(range(min(top_n, len(docs))))
        from alatris.prompts.rerank import RERANK_SYSTEM

        numbered = "\n".join(f"[{i}] {d[:500]}" for i, d in enumerate(docs))
        data = self.complete_json(
            Route.RERANK, RERANK_SYSTEM, f"QUESTION: {query}\n\nPASSAGES:\n{numbered}"
        )
        raw_scores = data.get("scores", []) if isinstance(data, dict) else []
        scores = [s for s in raw_scores if isinstance(s, dict)]
        ordered = sorted(scores, key=lambda s: s.get("s", 0), reverse=True)
        result = [
            int(s["i"])
            for s in ordered
            if isinstance(s.get("i"), int) and 0 <= int(s["i"]) < len(docs)
        ]
        return result[:top_n] or list(range(min(top_n, len(docs))))

    # -- streaming (async; for the user-facing answer route) -----------------
    async def stream(
        self, route: Route | str, system: str, user: str, **overrides: Any
    ) -> AsyncIterator[str]:
        """Yield answer tokens as they arrive. Mock yields the canned text."""
        resolved, cfg = self._cfg(route, overrides)
        if self.mode == "mock":
            for token in gateway_mock.mock_complete(resolved, user).split():
                yield token + " "
            return
        provider = cfg["provider"]
        async with self._async_sem:
            if provider in ("openai", "deepseek"):
                stream = await self._async_oai(provider).chat.completions.create(
                    model=cfg["model"],
                    messages=[
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    max_tokens=cfg.get("max_tokens", 2048),
                    temperature=cfg.get("temperature", 0.2),
                    stream=True,
                )
                async for chunk in stream:
                    delta = chunk.choices[0].delta.content
                    if delta:
                        yield delta
            elif provider == "gemini":
                agen = await self._gemini.aio.models.generate_content_stream(
                    model=cfg["model"],
                    contents=user,
                    config={
                        "system_instruction": system,
                        "temperature": cfg.get("temperature", 0.2),
                    },
                )
                async for chunk in agen:
                    if chunk.text:
                        yield chunk.text
            else:
                raise ValueError(f"unknown provider: {provider!r}")


_gateway: Gateway | None = None


def get_gateway() -> Gateway:
    """Return the process-wide gateway, built once from settings."""
    global _gateway
    if _gateway is None:
        _gateway = Gateway()
    return _gateway


def reset_gateway() -> None:
    """Drop the cached gateway (tests / mode changes)."""
    global _gateway
    _gateway = None
