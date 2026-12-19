"""Bounded structured generation for the three end-to-end replay arms only."""
from collections import Counter
from hashlib import sha256
import json

from .development import EXTRACTION_OPTIONS, save

LIMITS = ((3, 512), (1, 1024))


def schema_for(v2, limit):
    fields = {
        "memory_type": {"enum": ["FACT", "PREFERENCE", "GOAL", "RULE", "EVENT"]},
        "subject": {"type": "string", "maxLength": 64},
        "attribute": {"type": "string", "maxLength": 64},
        "value": {"type": "string"},
        "source_quote": {"type": "string"},
        "priority": {"enum": ["HIGH", "MEDIUM", "LOW"]},
    }
    if v2:
        fields.update(polarity={"enum": ["positive", "negative"]},
                      status={"enum": ["explicit", "inferred", "disputed", "confirmed"]})
    for field in ("subject", "attribute", "value", "source_quote"):
        fields[field]["minLength"] = 1
    required = list(fields)
    fields.update(expires_at={"type": "string"})
    return {"type": "array", "maxItems": limit,
            "items": {"type": "object", "properties": fields, "required": required,
                      "additionalProperties": False}}


class ExhaustedExtraction(RuntimeError):
    """Two unusable responses. Preserve prior grounded atoms for this turn."""


class CachedModel:
    """Never accept partial JSON or memoize failed requests as empty facts."""
    def __init__(self, llm, cache):
        self.llm = llm
        self.cache = cache
        self.stats = Counter()
        self.failure = None

    def complete_json(self, prompt, *, schema=None):
        try:
            return self._complete(prompt, v2=schema is None)
        except ExhaustedExtraction:
            # The application ends this pass and retains only earlier validated facts.
            raise
        except Exception as exc:
            # Extractors catch provider errors for live chat. Evaluation must stop.
            self.failure = exc
            raise

    def _complete(self, prompt, v2):
        self.stats["requests"] += 1
        key = sha256(json.dumps([prompt, v2, LIMITS, EXTRACTION_OPTIONS,
                                 self.llm.chat_model], sort_keys=True).encode()).hexdigest()
        path = self.cache / (key + ".cache")
        if path.exists():
            self.stats["reused"] += 1
            return json.loads(path.read_bytes())
        for limit, tokens in LIMITS:
            schema = schema_for(v2, limit)
            # Replace only the fixed output template, keeping all extraction rules
            # and the entire message. Reuse the supporting quote as content.
            prefix, marker, tail = prompt.partition("\nRules:\n")
            if marker:
                prefix = prefix.split("Your entire response", 1)[0]
                prompt_body = marker + tail
            else:
                prefix, prompt_body = "", prompt
            keys = ", ".join(schema["items"]["required"])
            instruction = (prefix + f"Return a JSON array with at most {limit} new facts. "
                           f"Use fields {keys}. Use EVENT for completed actions, including sales. "
                           "Give a short nonempty attribute. Use positive polarity for assertions. "
                           "Copy the complete value and a verbatim "
                           "source_quote containing the action and value from the current message. "
                           "Only include expires_at for an explicit expiry. Return [] if none.\n")
            body = dict(model=self.llm.chat_model, stream=False, format=schema,
                        messages=[dict(role="user", content=instruction + prompt_body)],
                        options=dict(EXTRACTION_OPTIONS, num_predict=tokens))
            self.stats["calls"] += 1
            response = self.llm.http.post("/api/chat", timeout=240, json=body)
            response.raise_for_status()
            result = response.json()
            self.stats["generated_tokens"] += result.get("eval_count", 0)
            if result.get("done_reason") == "length":
                self.stats["cutoffs"] += 1
                continue
            if not result.get("done") or result.get("done_reason") != "stop":
                raise RuntimeError("Incomplete Ollama stream")
            try:
                rows = json.loads(result["message"]["content"])
            except json.JSONDecodeError:
                self.stats["malformed"] += 1
                continue
            required = set(schema["items"]["required"])
            if (not isinstance(rows, list) or len(rows) > limit or
                    any(not isinstance(r, dict) or not required <= r.keys() for r in rows)):
                self.stats["malformed"] += 1
                continue
            if limit == 1:
                self.stats["recovered"] += 1
            for row in rows:
                row["content"] = row["source_quote"]
            save(path, rows)
            return rows
        self.stats["discarded"] += 1
        raise ExhaustedExtraction("No complete extraction after retry")
