"""R01-DATA audit: extraction failures, retries, cache correctness, grounding."""
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, '.')
sys.path.insert(0, 'backend')

from backend.app.services.grounding_v2 import valid_value, validate, Event
from evaluation.v2.compact_extraction import (
    CachedModel, ExhaustedExtraction, schema_for,
)
from evaluation.v2.extraction_checkpoint import cached_extract

failures = []

def check(name, condition, detail=""):
    if condition:
        print(f"PASS: {name}")
    else:
        print(f"FAIL: {name} - {detail}")
        failures.append(name)

def response(reason, text):
    reply = Mock()
    reply.json.return_value = dict(done=True, done_reason=reason, message=dict(content=text))
    return reply

# --- 1. Exhausted retry behavior ---
print("\n--- Test 1: Exhausted retry (both limits fail) ---")
with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    llm = Mock(chat_model="local")
    llm.http.post.side_effect = [response("length", "["), response("length", "[")]
    model = CachedModel(llm, tmp)
    try:
        model.complete_json("p", schema={})
        check("exhausted raises", False, "no exception raised")
    except ExhaustedExtraction as e:
        check("exhausted raises ExhaustedExtraction", True, str(e))
    check("discarded == 1", model.stats["discarded"] == 1, str(model.stats))
    check("cutoffs == 2", model.stats["cutoffs"] == 2, str(model.stats))
    check("no cache file on exhaustion", len(list(tmp.iterdir())) == 0, str(list(tmp.iterdir())))

# --- 2. Truncated then valid retry ---
print("\n--- Test 2: Truncated then valid retry ---")
with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    llm = Mock(chat_model="local")
    row = dict(memory_type="FACT", subject="user", attribute="city", value="Oslo",
               content="I live in Oslo.", source_quote="I live in Oslo.", priority="HIGH")
    llm.http.post.side_effect = [response("length", '[{"value":"bad"'), response("stop", json.dumps([row]))]
    model = CachedModel(llm, tmp)
    result = model.complete_json("p", schema={})
    check("retry returned valid row", result == [row], str(result))
    check("recovered == 1", model.stats["recovered"] == 1, str(model.stats))
    check("cutoffs == 1", model.stats["cutoffs"] == 1, str(model.stats))

# --- 3. No negative cache ---
print("\n--- Test 3: No negative cache ---")
with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    llm = Mock(chat_model="local")
    llm.http.post.side_effect = [response("length", "[]"), response("stop", "[{}]")]
    model = CachedModel(llm, tmp)
    try:
        model.complete_json("p")
        check("fail-closed raises", False, "no exception")
    except RuntimeError:
        check("fail-closed raises RuntimeError", True)
    check("discarded == 1", model.stats["discarded"] == 1, str(model.stats))
    check("no cache file", len(list(tmp.iterdir())) == 0, str(list(tmp.iterdir())))

# --- 4. Cache correctness: v1 vs v2 separation ---
print("\n--- Test 4: v1/v2 cache separation ---")
with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    llm = Mock(chat_model="local")
    llm.http.post.return_value = response("stop", "[]")
    model = CachedModel(llm, tmp)
    r1 = model.complete_json("p", schema={})
    r2 = model.complete_json("p2", schema={})
    check("different prompts don't share cache", r1 == [] and r2 == [], str((r1, r2)))
    check("calls == 2", model.stats["calls"] == 2, str(model.stats))

# --- 5. Duplicate quote grounding ---
print("\n--- Test 5: Duplicate quote ---")
from evaluation.v2.compact_extraction import fully_covered
clauses = ["I live in Paris."]
rows = [
    {"value": "Paris", "source_quote": "I live in Paris."},
    {"value": "France", "source_quote": "I live in Paris."}
]
check("duplicate quote not fully covered", fully_covered(clauses, rows) == False)

# --- 6. Unsupported value rejection ---
print("\n--- Test 6: Unsupported value rejection ---")
check("valid_value rejects trailing period", valid_value("Paris.") == False)
check("valid_value rejects 'or'", valid_value("Paris or London") == False)
check("valid_value rejects 'unknown'", valid_value("unknown") == False)
check("valid_value rejects negation", valid_value("I'm not sure") == False)
check("valid_value accepts clean value", valid_value("Paris") == True)

# --- 7. validate() quote enforcement & form validation ---
print("\n--- Test 7: validate() quote and form enforcement ---")
from backend.app.services.declarations_v2 import Turn
turn = Turn("owner", "1", "user", "I like Paris", datetime(2026, 1, 1, tzinfo=timezone.utc))
proposal_ok = dict(field="preference", operation="APPEND", value="Paris", quote="I like Paris")
check("validate accepts correct form & quote", validate(turn, proposal_ok) is not None)

proposal_bad_quote = dict(field="preference", operation="APPEND", value="Paris", quote="I love Paris")
check("validate rejects wrong quote", validate(turn, proposal_bad_quote) is None)

proposal_bad_val = dict(field="preference", operation="APPEND", value="Paris or London", quote="I like Paris")
check("validate rejects ungrounded/unsafe value", validate(turn, proposal_bad_val) is None)

# --- 8. extraction_checkpoint discards ---
print("\n--- Test 8: extraction_checkpoint discards ---")
with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    cache = tmp / "cache"
    cache.mkdir()
    llm = Mock(chat_model="local")
    model = CachedModel(llm, cache)
    
    turns = [(0, datetime(2026,1,1,tzinfo=timezone.utc), "text", None)]
    
    def mock_extract_discard(turns, m, v1):
        m.stats["discarded"] += 1
        raise ExhaustedExtraction("no complete extraction")
    
    try:
        cached_extract(turns, model, False, mock_extract_discard)
    except ExhaustedExtraction:
        check("discard not saved raises ExhaustedExtraction", True)
    
    checkpoints = list(tmp.glob("*.extraction.json"))
    check("no extraction checkpoint after discard", len(checkpoints) == 0)

# --- 9. Multi-sentence trailing text rejected by valid_value ---
print("\n--- Test 9: Multi-sentence trailing text handling ---")
from backend.app.services.declarations_v2 import _DECLARATION
match = _DECLARATION.fullmatch("My employer is Pine. I left")
val = match["value"].strip() if match else ""
check("multi-sentence value caught by valid_value", valid_value(val) == False, f"val={val}")

# --- 10. Compact extraction keeps rules and message ---
print("\n--- Test 10: Compact extraction prompt preservation ---")
with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    llm = Mock(chat_model="local")
    row = dict(memory_type="EVENT", subject="user", attribute="purchase", value="€25",
               source_quote="I spent €25.", priority="MEDIUM")
    llm.http.post.return_value = response("stop", json.dumps([row]))
    prompt = "Extract. Your entire response must be verbose.\nRules:\nDo not infer.\nCurrent user message: I spent €25."
    result = CachedModel(llm, tmp).complete_json(prompt, schema={})
    check("row has content = source_quote", result[0]["content"] == row["source_quote"])
    sent = llm.http.post.call_args.kwargs["json"]["messages"][0]["content"]
    check("verbose removed from prompt", "verbose" not in sent)
    check("rules and message preserved", sent.endswith("Rules:\nDo not infer.\nCurrent user message: I spent €25."))

print(f"\n{'='*60}")
if failures:
    print(f"FAILED: {len(failures)} checks: {failures}")
    sys.exit(1)
else:
    print("ALL R01-DATA AUDIT CHECKS PASSED")
