# Manual persona evaluation

Eight fictional conversation pairs, 24 dated sessions, 96 turns and 32 questions. Use this as a practice set. The answers are available in this repository, so keep reviewers away from the repository until they submit their ratings.

## Windows remote desktop

Start PostgreSQL and Ollama. Use PowerShell in the project root with Python 3.11+ and PostgreSQL command-line tools installed. Create the dedicated database once. Replace the example password with a URL-encoded local password in your shell only.

~~~powershell
git pull --ff-only origin main
py -m venv backend/.venv
$python = ".\backend\.venv\Scripts\python.exe"
& $python -m pip install -r backend/requirements.txt requests openpyxl
ollama pull llama3.2:3b
ollama pull all-minilm
createdb -U postgres memory_phase3b_manual
$env:DATABASE_URL = "postgresql+psycopg2://postgres:YOUR_PASSWORD@localhost:5432/memory_phase3b_manual"
& $python evaluation/manual/run_review.py --smoke
& $python evaluation/manual/run_review.py
~~~

The smoke test saves one question. Repeat the final command after interruption. Use --model deepseek-r1:8b to run a second installed model for extraction and reading. Reasoning models can exhaust the reader token budget. Inspect the saved traces for extraction errors or empty outputs. Use one process per model. The run directory depends on the model digests, data and code. Keep the printed directory private.

## Reviewing replies

The runner uses the Phase 3B harness. Each question gets a fresh replay of all 12 speaker-labelled turns as user-provided transcript text. Source dates are supplied to vector retrieval. Structured extraction receives the speaker-labelled content with session boundaries. Extraction can vary between questions. Four configurations run, including a quotation diagnostic retained in the JSON traces. The two shuffled reviewer files cover the three main systems only, 32 questions × 3 replies each.

Give each reviewer Conversation-guide.docx and one generated reviewer workbook from local-runs. They fill in columns F–J independently. Collect copies privately. Use Organizer.xlsx to map codes and check expected answers after ratings are locked. For manual generation, copy replies into column E of Reviewer.xlsx using the organizer code map. The original 72-response reporting script uses a different format.
