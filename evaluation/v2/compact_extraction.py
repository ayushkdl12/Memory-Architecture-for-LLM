"""Bounded structured generation for the three end-to-end replay arms only."""
from collections import Counter
from hashlib import sha256
import json
import re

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


def fully_covered(clauses, rows):
    """Avoid a duplicate pass only for simple assertions with grounded values."""
    if not rows or len(rows) >= LIMITS[0][0] or len(rows) != len(clauses):
        return False
    for clause in clauses:
        if re.search(r"\b(and|or|but|also|except|instead|plus|while|with)\b|[,\n:]", clause, re.I):
            return False
        if len(clause.split()) > 24 or len(re.findall(r"\d+(?:\.\d+)?", clause)) > 1:
            return False
    matched = set()
    for row in rows:
        quote, value = row["source_quote"].strip(), row["value"].strip()
        if not quote or not value:
            return False
        pattern = r"(?<!\w)" + re.escape(value) + r"(?!\w)"
        if not re.search(pattern, quote):
            return False
        hits = [i for i, clause in enumerate(clauses) if quote in clause]
        if len(hits) != 1 or hits[0] in matched:
            return False
        matched.add(hits[0])
    return True


class ExhaustedExtraction(RuntimeError):
    """Two unusable responses. Preserve prior grounded atoms for this turn."""


class CachedModel:
    """Never accept partial JSON or memoize failed requests as empty facts."""
    def __init__(self, llm, cache):
        self.llm = llm
        self.cache = cache
        self.stats = Counter()
        self.failure = None

    def begin_turn(self, text, is_question):
        self.pending = [part.strip() for part in re.split(r"(?<=[.!?])\s+|;\s*", text)
                        if part.strip() and not is_question(part.strip())]
        self.covered = False

    def complete_json(self, prompt, *, schema=None):
        if getattr(self, "covered", False):
            self.stats["avoided_passes"] += 1
            return []
        try:
            rows = self._complete(prompt, v2=schema is None)
            if getattr(self, "pending", None) and rows and not self.retry:
                self.covered = fully_covered(self.pending, rows)
            return rows
        except ExhaustedExtraction:
            # The application ends this pass and retains only earlier validated facts.
            raise
        except Exception as exc:
            # Extractors catch provider errors for live chat. Evaluation must stop.
            self.failure = exc
            raise

    def _post(self, body):
        import time
        import httpx

        for attempt in range(2):
            self.stats["calls"] += 1
            try:
                response = self.llm.http.post("/api/chat", timeout=240, json=body)
                response.raise_for_status()
                return response
            except httpx.HTTPStatusError as exc:
                # A deterministic generation abort needs the smaller schema,
                # not a transport retry with an identical prompt and seed.
                if exc.response.status_code == 500:
                    try:
                        detail = exc.response.json()
                    except ValueError:
                        detail = None
                    if (isinstance(detail, dict) and detail.get("error") ==
                            "prediction aborted, token repeat limit reached"):
                        return None
                if attempt or exc.response.status_code not in (500, 502, 503, 504):
                    raise
            except (httpx.NetworkError, httpx.TimeoutException, httpx.RemoteProtocolError):
                if attempt:
                    raise
            self.stats["provider_retries"] += 1
            time.sleep(1)

    def _complete(self, prompt, v2):
        self.stats["requests"] += 1
        key = sha256(json.dumps([prompt, v2, LIMITS, EXTRACTION_OPTIONS,
                                 self.llm.chat_model], sort_keys=True).encode()).hexdigest()
        path = self.cache / (key + ".cache")
        if path.exists():
            self.stats["reused"] += 1
            saved = json.loads(path.read_bytes())
            self.retry = saved["retry"]
            return saved["rows"]
        repeated = False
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
            if repeated:
                body["messages"][0]["content"] += (
                    "\nReturn only one short, explicitly supported fact. Use a brief verbatim "
                    "quote and a concise value. Do not repeat text. Return [] if uncertain."
                )
            response = self._post(body)
            if response is None:
                repeated = True
                self.stats["repeat_aborts"] += 1
                self.stats["cutoffs"] += 1
                continue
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
            self.retry = limit == 1
            save(path, dict(rows=rows, retry=self.retry))
            return rows
        self.stats["discarded"] += 1
        raise ExhaustedExtraction("No complete extraction after retry")
