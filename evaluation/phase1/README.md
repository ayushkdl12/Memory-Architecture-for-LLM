# Phase 1 memory checks

Six messages went through the live Ollama extractor and temporal manager in isolated PostgreSQL transactions. The run saved model proposals, write actions and active row IDs in results.json. A narrow parser supplies grounded atoms for explicit personal goals, targets and preferences with a named attribute. These examples exercise that parser alongside the model. They measure application behaviour on explicit updates.

| Correction | Replaced | Still active with the same record ID |
|---|---|---|
| Running distance | 5 km → 10 km | Reading target of 12 books |
| Editor theme | Solarized → Nord | Terminal theme Dracula |

Each case produced two inserts followed by one version update. The 50 standalone greetings, filler phrases and acknowledgements yielded zero atoms. These examples are covered by the social-turn guard. Context-dependent one-word answers remain a separate evaluation problem.

The full backend suite passed 55 tests with one dependency deprecation warning, including retrieval through actual NumPy and Chroma stores. The optional Chroma package was installed only for verification. Both stores now return the memory ID and cosine score expected by the retrieval engine. Chroma's existing index supplies its shortlist before cosine rescoring.

The schema inspection confirmed the source-message ID, session ID, category, retention status and update timestamp columns. Priority uses the labels LOW, MEDIUM, HIGH and CRITICAL. The temporal manager versions FACT, PREFERENCE, GOAL and RULE. Distinct events accumulate. FACT, PREFERENCE and GOAL share a unique active subject/attribute slot per user; separate named goals or preferences use separate attributes. These checks do not resolve every ambiguous paraphrase or verify concurrent corrections. Retention weights and thresholds appear in config.json. Ollama used model-default decoding; repeated proposals can vary.

To repeat, run from backend with a dedicated empty PostgreSQL database whose name begins with memory_phase1_, set DATABASE_URL, LLM_PROVIDER=ollama and PYTHONPATH=., then run .venv/bin/python ../evaluation/phase1/check.py. The runner replaces results.json with its new observations. Use a separate disposable database for the full pytest suite.
