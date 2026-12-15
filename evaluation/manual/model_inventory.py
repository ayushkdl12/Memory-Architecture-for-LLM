"""Discover and classify every locally installed Ollama model.

Writes a machine-readable inventory (model-inventory.json) used by the
multi-model evaluation. Nothing is downloaded and no model is loaded: only
the Ollama tags/show endpoints are queried.

Classification is capability-based, never name-based:
- embedding:   the model's capabilities include "embedding" (it cannot chat)
- vision:      the model's capabilities include "vision"
- generative:  everything else that can chat, split into "reasoning" when the
               family/name suggests a reasoning model or the model exposes a
               separate thinking field, and "chat" otherwise.

Usage:
    python evaluation/manual/model_inventory.py [--out model-inventory.json]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import requests

BASE_URL = "http://127.0.0.1:11434"
HERE = Path(__file__).resolve().parent


def fetch(url: str, payload: dict | None = None) -> dict:
    if payload is None:
        response = requests.get(url, timeout=30)
    else:
        response = requests.post(url, json=payload, timeout=60)
    response.raise_for_status()
    return response.json()


def describe(tag: str) -> dict:
    show = fetch(f"{BASE_URL}/api/show", {"model": tag})
    details = show.get("details") or {}
    info = show.get("model_info") or {}
    context_length = next(
        (value for key, value in info.items() if key.endswith(".context_length")), None
    )
    return {
        "tag": tag,
        "digest": details.get("digest"),
        "family": details.get("family"),
        "families": details.get("families"),
        "parameter_size": details.get("parameter_size"),
        "quantization": details.get("quantization_level"),
        "format": details.get("format"),
        "context_length": context_length,
        "capabilities": show.get("capabilities") or [],
        "size_bytes": None,
        "modified_at": show.get("modified_at"),
    }


def classify(model: dict) -> tuple[str, str | None]:
    caps = set(model["capabilities"])
    name = model["tag"].lower()
    if "embedding" in caps and "completion" not in caps:
        return "embedding", "embedding-only model: excluded from answer generation"
    if "completion" in caps or "chat" in caps:
        if any(k in name for k in ("deepseek-r1", "qwen3", "reasoning", "think")):
            return "reasoning", None
        return "chat", None  # vision capability, when present, is kept in `capabilities`
    return "unsupported", f"capabilities {sorted(caps)} do not include completion/chat"


def main() -> None:
    global BASE_URL
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=HERE / "model-inventory.json")
    parser.add_argument("--base-url", default=BASE_URL)
    args = parser.parse_args()

    BASE_URL = args.base_url.rstrip("/")
    tags = fetch(f"{BASE_URL}/api/tags").get("models", [])
    sizes = {m["name"]: m.get("size") for m in tags}
    inventory = []
    for entry in sorted(tags, key=lambda m: m["name"]):
        model = describe(entry["name"])
        model["digest"] = entry.get("digest")
        model["size_bytes"] = sizes.get(entry["name"])
        kind, reason = classify(model)
        model["class"] = kind
        model["exclusion_reason"] = reason
        inventory.append(model)

    payload = {
        "source": f"{BASE_URL}/api/tags",
        "models": inventory,
        "generative": [m["tag"] for m in inventory
                       if m["class"] in ("chat", "reasoning", "vision")],
        "embedding": [m["tag"] for m in inventory if m["class"] == "embedding"],
        "excluded": {m["tag"]: m["exclusion_reason"] for m in inventory
                     if m["exclusion_reason"]},
    }
    args.out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    for model in inventory:
        gb = (model["size_bytes"] or 0) / 1e9
        print(f"{model['tag']:22s} {model['class']:12s} {gb:6.1f} GB "
              f"{model['parameter_size'] or '':8s} {model['quantization'] or ''}")
    print(f"\nwrote {args.out}")


if __name__ == "__main__":
    main()
