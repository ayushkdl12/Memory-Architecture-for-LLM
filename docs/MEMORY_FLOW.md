# How chat becomes memory

In the evaluated local configuration, Llama 3.2 3B proposes structured memories, Python decides which candidates become active records, PostgreSQL preserves the records and their history, and all-minilm embeds text for similarity search. Llama is called again to write the final reply. Model weights stay fixed.

## Three live chat modes

```mermaid
flowchart TB
  A["User message"] --> B["Save original message in its chat session"]
  B --> C{"Selected memory system"}
  C -->|No memory| N["Current request and system instructions"]
  C -->|Vector memory| V["Read earlier user messages in this session"]
  V --> W["Embed query and excerpts • rank by cosine similarity"]
  W --> X["Up to 8 excerpts • 1,200 characters"]
  C -->|Memory architecture| E["Question guard, then Llama proposes typed atoms"]
  E --> F["Python validates, normalizes and versions candidates"]
  F --> G[("PostgreSQL atoms and version history")]
  G --> H["Embed active atom content for retrieval"]
  H --> I["Find candidates • check active rows • rank • fit context"]
  I --> J["Memory context and supplied chat history"]
  N --> K["Llama generates reply"]
  X --> K
  J --> K
  K --> L["Save reply and retrieval trace"]
```

The diagram shows the normal path. A question can produce zero new atoms and still retrieve earlier ones. System settings can supply custom instructions in all modes. Architecture mode can also add web-search context when enabled. Saving the transcript and including it in a later model prompt are separate operations. Switching modes selects how the next request is processed. Opening an old chat displays its saved messages without re-extracting them.

## What a memory atom represents

An atom is one structured claim or instruction. Its type can be FACT (a state or attribute), EVENT (an occurrence), PREFERENCE (a like or choice), GOAL (an intended outcome), or RULE (a standing user instruction). One message can yield zero, one, or several atoms. The model proposes fields including category, subject, attribute, value, a readable sentence, priority and confidence. Python and the database attach identity, source, lifecycle and access metadata. Newly accepted chat atoms carry a verbatim source quote. Older and manually imported rows may have no quote. A RULE atom such as “always use metric units” is user data; validation and versioning rules are Python logic.

## Write path in live architecture mode

1. The chat route saves the user message and obtains its session ID and message ID. It performs retention housekeeping before extraction.
2. Python separates sentence-like clauses and skips extraction when all are question-like. A declaration followed by a separate question remains eligible.
3. The extractor formats the current message into a structured-output prompt. Llama interprets it and returns proposed JSON records. Python can request up to three passes, providing candidates already found and stopping when a pass adds nothing new. The caller supplies up to six earlier turns. Extraction sees a bounded tail of that context to resolve references. Accepted values must appear in a quote from a declarative clause of the current message. When the model omits a usable quote, Python looks for a current clause containing the literal value. This checks textual support; the subject or interpretation can still be mistaken. Final answer generation separately receives the history supplied by the chat client.
4. Python normalizes type and field names, maps known attribute synonyms, checks for required subject, attribute, value and content, and deduplicates by type, subject, attribute and value. Confidence comes from the model when usable, otherwise from the priority mapping. The default auto-confirmation threshold is 0.6. Confirmation is an application status and does not establish factual accuracy. For expiry, the calendar selection takes precedence, followed by a model-supplied date and then supported date phrases parsed in Python.
5. The temporal manager looks up an active record for the same user, subject and attribute. With a new key it inserts an atom. A repeated matching versioned value reinforces the row, raising confidence by 0.1 up to 1.0. A changed versioned value closes the prior row, inserts the new row, and links them in fact_versions. Different events can accumulate. For an event, reinforcement requires the matched row to have the same type, value and content. The lookup compares one active match; different keys for the same real-world attribute can leave two conflicting records active.
6. PostgreSQL stores the atom with user_id, session_id, source_message_id, valid_from, valid_until, expiry and status. Reinforcing an existing row keeps its original source pointer. In live chat, valid_from denotes when the record became active; it can differ from when the event described in the text occurred. The application embeds the atom’s readable content and removes closed versions from the vector index.

## Read path and formulas

| Mode | Source available on the next request | Selection for the answer |
|---|---|---|
| No memory | The transcript is retained for the interface | Current request and instructions; empty history and memory context |
| Vector memory | Earlier user messages from this session, excluding the incoming message | Embed the request and reuse saved Ollama excerpt vectors keyed by message ID and embedding-model digest. Sort by cosine similarity, take up to eight, and truncate joined text at 1,200 characters |
| Memory architecture | Active atoms belonging to the user, potentially from multiple sessions | Semantic lookup, database filtering, standing rules, type filtering, priority ordering and bounded prompt assembly |

Cosine similarity is the query–item dot product divided by the product of their vector lengths. It measures proximity between representations. It does not establish that an excerpt or atom answers the question.

In architecture mode the default semantic lookup asks for eight candidates with a minimum similarity of 0.12. PostgreSQL supplies active rows for this user with open validity. Python adds eligible standing rules and keeps goals for queries containing task-related keywords. It sorts by standing-rule status, priority, recency and then similarity. The default context builder fits at most six atoms into 1,200 characters. A retrieved atom can therefore be absent from the answer prompt. The inspector distinguishes active inventory, ranked candidates and exact injected memory. The live inventory is scoped to the selected chat, while architecture retrieval can use other sessions belonging to the same user.

Retention is another decision. Its default score is 0.4 × priority-based importance + 0.3 × recency + 0.2 × access frequency + 0.1 × type-based utility. Recency decays exponentially with age and access frequency is a sigmoid of access count. Pinning, expiry, standing rules, critical priority, event age, and session-idle policies also affect eligibility. These calculations operate on memories already extracted.

## Why benchmark atoms have different origins

| Run | Input used to create architecture memories |
|---|---|
| Live chat | Current user message passed to the live Llama extractor |
| Controlled free-response experiment | Newly authored user turns passed to the live extractor |
| LongMemEval oracle pilot | Dated, speaker-labeled user/assistant exchanges passed to the live extractor in chronological order |
| LoCoMo-MC10 deterministic replay | Supplied speaker observations mapped to FACT records and event-summary entries mapped to EVENT records by importer code. Each source sentence supplies the value and content. Those test memories did not require Llama to discover facts in raw turns |

A recorded LongMemEval case illustrates the distinction between extraction and retrieval. In the charity 5K question, the raw exchange inventory contained 25:50, the correct updated time. The active architecture inventory contained 27:12 and lacked the literal updated time. The architecture prompt included the older time, and the answer repeated it. The vector system returned 25:50. The trace establishes what survived into the active store and prompt; by itself it cannot distinguish a missed extraction from a later update or replacement.

## Implementation and evidence

- [Live chat routing](../backend/app/routers/chat.py), [vector-only selection](../backend/app/services/chat_memory.py)
- [Extraction prompt and validation](../backend/app/services/extractor.py), [temporal versioning](../backend/app/services/temporal.py), [database models](../backend/app/models.py)
- [Retrieval](../backend/app/services/retrieval.py), [prompt assembly](../backend/app/services/context.py), [retention](../backend/app/services/retention.py)
- [LoCoMo deterministic importer](../backend/scripts/ingest_locomo.py), [LongMemEval runner](../evaluation/longmemeval/pilot.py), [recorded pilot traces](../frontend/public/longmemeval-pilot.json)
