# Windows T3 operator for V2

The Mac writes code. Run readiness checks and the frozen reader pilot on the Windows PC for this milestone. The implementation and push instructions in memory-v2.md are for the Mac. Keep all private data local. Do not open evaluation/validation, change files tracked by Git, push, install models, start training, or run any other benchmarks.

Confirm you are on the Windows PC in the ayushkdl12/Memory-Architecture-for-LLM checkout. Check git status --short --branch and git fetch origin. If dirty or divergent, preserve the checkout and stop. Switch to codex/memory-v2-information-temporal tracking the same origin branch, fast-forward only. Verify HEAD equals origin/codex/memory-v2-information-temporal and review the incoming code before running it. Stop on errors.

From the repository root in PowerShell run each command separately. Use python instead of py -3 if needed.

    git rev-parse HEAD
    py -3 -m unittest discover -s evaluation/v2 -v
    py -3 evaluation/v2/desktop_check.py
    git status --short --branch

After successful checks inspect the newest local inventory privately. Run one batch with one --model argument per verified offline reader_candidate. Substitute exact tags. Readers run sequentially. If a reader fails, check the final counts and retry only incomplete readers after diagnosis. Skip uncertain or cloud models. Do not download anything.

    py -3 -m evaluation.v2.pilot --model "FIRST_LOCAL_TAG" --model "SECOND_LOCAL_TAG"

Each completed run must contain six cases with four arms each and a complete marker. Keep incomplete runs separate. This is a frozen-context reader pilot with a known single-slot assumption. Mention flags are diagnostics only. Do not claim end-to-end performance. Check git status again.

Report only commit SHA, test counts, completed reader count, completed case counts and sanitized blockers. Keep inventory files, machine details, answers and data private. Training requires a separately approved training split and a leakage check against all evaluation sets. Never train on test cases.

Before launching any model, and again after the batch finishes, run this read-only check.

    py -3 -m evaluation.v2.status

Counts include retries across revisions. Check local headers for revision, model digest and dataset identity before deciding what remains. Check active processes separately. Skip any matching completed or running job. Report counts only. A partial file alone cannot establish whether a reader is running.

For a verified offline Windows inventory, the batch shortcut is `py -3 -m evaluation.v2.desktop_run` from the repository root. Use it instead of the manual batch when all local completion candidates are eligible. It tests first and skips complete matching digests for the same commit, data, options and Ollama version. Review prior revisions separately. Do not run both launchers.

## Follow-up for the existing pilot

For the requested model comparison, run the following after syncing the V2 branch.
Do not repeat the pilot. Keep the results local and report only model tags,
matched counts and aggregate mention diagnostics to the project owner.

    py -3 -m evaluation.v2.compare --commit 2432464

Each pair counts expected mentions without stale text and any stale mention.
A zero denominator means unavailable. The tool chooses one run per configuration,
preferring complete runs, then the most matched cases, then earliest modification
time. Keep incomplete runs separate from completed runs.

Once the pilot processes stop, validate each confirmed local reader sequentially
with the following command, substituting the exact installed tag. Skip checks
already completed for the same code and model. Report failures without relaxing
the validator. This checks three synthetic scenarios on the replay path only.

    py -3 -m evaluation.v2.local_extractor --model "LOCAL_TAG"
