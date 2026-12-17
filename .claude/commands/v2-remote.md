# Windows T3 operator for V2

The Mac writes code. Run only readiness checks on the Windows PC for this milestone. The implementation and push instructions in memory-v2.md are for the Mac. Keep all private data local. Do not open evaluation/validation, change files tracked by Git, push, install models, start training, or run benchmarks yet.

Confirm you are on the Windows PC in the ayushkdl12/Memory-Architecture-for-LLM checkout. Check git status --short --branch and git fetch origin. If dirty or divergent, preserve the checkout and stop. Switch to codex/memory-v2-information-temporal tracking the same origin branch, fast-forward only. Verify HEAD equals origin/codex/memory-v2-information-temporal and review the incoming code before running it. Stop on errors.

From the repository root in PowerShell run each command separately. Use python instead of py -3 if needed.

    git rev-parse HEAD
    py -3 -m unittest discover -s evaluation/v2 -v
    py -3 evaluation/v2/desktop_check.py
    git status --short --branch

Report only commit SHA, test counts, number of local reader candidates and sanitized blockers. Keep inventory files, machine details and model data private. Wait for the Mac's paired evaluation runner. Training requires a separately approved training split and a leakage check against all evaluation sets. Never train on test cases.
