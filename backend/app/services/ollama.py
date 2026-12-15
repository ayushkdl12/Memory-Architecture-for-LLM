"""Local LLM backend via Ollama (fully offline, no API key).

Implements the same contract as `LLMService` (Gemini) so the rest of the
memory architecture is untouched:

  - stream_chat   -> POST /v1/chat/completions (stream=true)
  - complete_json -> POST /api/chat (format=json)
  - embed         -> POST /api/embed
  - describe_image -> POST /api/generate (images=<base64>)
"""
from __future__ import annotations

import base64
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx

from .llm import LLMError, _parse_json


class OllamaLLM:
    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        chat_model: str = "llama3.2:3b",
        embed_model: str = "all-minilm",
        vision_model: str = "",
        http: httpx.Client | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.chat_model = chat_model
        self.embed_model = embed_model
        self.vision_model = vision_model
        self.http = http or httpx.Client(base_url=self.base_url, timeout=600)

    # -- guardrails ---------------------------------------------------------
    def _require(self):
        try:
            self.http.get("/api/tags")
        except Exception as exc:
            raise LLMError(
                f"Cannot reach Ollama at {self.base_url}. "
                f"Run `ollama serve` and pull the models first. ({exc})"
            ) from exc

    # -- chat -----------------------------------------------------------------
    def stream_chat(
        self,
        *,
        system: str | None,
        turns: list[dict[str, str]],  # [{"role": "user"|"assistant", "content": ...}]
        new_user_text: str,
    ) -> Any:
        """Stream a chat completion; yields objects with `.text`."""
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        for t in turns:
            role = "assistant" if t.get("role") == "assistant" else "user"
            messages.append({"role": role, "content": t["content"]})
        messages.append({"role": "user", "content": new_user_text})

        with self.http.stream(
            "POST",
            "/v1/chat/completions",
            json={"model": self.chat_model, "messages": messages, "stream": True},
        ) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if not line or not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    chunk = json.loads(payload)
                except ValueError:
                    continue
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                content = delta.get("content")
                if content:
                    yield SimpleNamespace(text=content)

    # -- one-shot JSON generation (memory extraction) ------------------------------
    def complete_json(self, prompt: str, *, schema: dict | None = None) -> Any:
        payload: dict = {
            "model": self.chat_model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "format": schema or "json",
        }
        # Thinking models (DeepSeek-R1, Qwen3-thinking) spend the whole output
        # budget reasoning before emitting JSON; with format=json the visible
        # content can come back empty while `thinking` holds the reasoning.
        # Disable thinking for structured extraction -- it is latency, not
        # accuracy, for this constrained task. Ollama silently ignores the
        # flag for models that do not support it.
        if self.chat_model.split(":")[0].lower().startswith(
                ("deepseek-r1", "qwen3")
        ):
            payload["think"] = False
        resp = self.http.post("/api/chat", json=payload)
        resp.raise_for_status()
        message = resp.json().get("message", {})
        text = message.get("content", "")
        if not text.strip() and message.get("thinking"):
            # Fallback: extract any JSON object/array from the reasoning text
            # rather than failing extraction outright.
            import re as _re

            m = _re.search(r"(\[.*\]|\{.*\})", message["thinking"], _re.S)
            text = m.group(1) if m else ""
        return _parse_json(text)

    # -- embeddings --------------------------------------------------------------
    def embedding_cache_key(self):
        try:
            response = self.http.get("/api/tags")
            response.raise_for_status()
        except httpx.HTTPError:
            return None
        name = self.embed_model if ":" in self.embed_model else self.embed_model + ":latest"
        digest = next((m["digest"] for m in response.json()["models"] if m["name"] == name), None)
        return f"ollama/{name}/{digest}" if digest else None

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        resp = self.http.post(
            "/api/embed", json={"model": self.embed_model, "input": texts}
        )
        resp.raise_for_status()
        return [list(e) for e in resp.json().get("embeddings", [])]

    # -- image understanding -------------------------------------------------------
    def describe_image(self, image_path: str, prompt: str | None = None) -> str:
        """Caption an image using the configured vision model."""
        model = self.vision_model or self.chat_model
        if not self.vision_model:
            raise LLMError(
                "Ollama has no vision model configured. Set OLLAMA_VISION_MODEL in "
                "backend/.env (e.g. OLLAMA_VISION_MODEL=qwen2.5vl:3b) and run "
                f"`ollama pull qwen2.5vl:3b`, or use LLM_PROVIDER=gemini for photos."
            )
        prompt = prompt or (
            "Describe this photo in 1-2 concise sentences for a memory "
            "assistant. Mention people, objects, places, and any visible text."
        )
        data = {
            "model": model,
            "prompt": prompt,
            "images": [base64.b64encode(Path(image_path).read_bytes()).decode()],
            "stream": False,
        }
        try:
            resp = self.http.post("/api/generate", json=data)
            resp.raise_for_status()
        except Exception as exc:
            raise LLMError(
                f"Vision model '{model}' failed. Is it pulled? "
                f"Try `ollama pull {model}`. ({exc})"
            ) from exc
        return (resp.json().get("response") or "").strip()
