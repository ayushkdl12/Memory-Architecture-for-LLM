"""Check Qwen3 final-answer completion on the first correction case at a larger cap."""
import json
from urllib.request import Request, urlopen
from run import ARMS, OUT, URL, cases, score

if __name__ == "__main__":
    dataset, key, question, contexts, reference, stale = next(cases())
    model = "qwen3:4b"
    with urlopen(URL+"tags") as response:
        digest = next(m["digest"] for m in json.load(response)["models"] if m["name"] == model)
    rows = []
    for arm in ARMS:
        prompt = f"Use current facts to answer briefly. If unavailable, answer Unknown.\nContext:\n{contexts[arm]}\nQuestion: {question}"
        payload = dict(model=model, prompt=prompt, stream=False, think=True,
                       options=dict(temperature=0, seed=42, num_ctx=4096, num_predict=1024))
        with urlopen(Request(URL+"generate", data=json.dumps(payload).encode(),
                             headers={"Content-Type":"application/json"}), timeout=300) as response:
            body = json.load(response)
        answer = body["response"].strip()
        rows.append(dict(case=key, model=model, digest=digest, arm=arm, context=contexts[arm],
                         question=question, reference=reference, answer=answer, cap=1024,
                         stop=body.get("done_reason"), generated_tokens=body.get("eval_count"),
                         **score(dataset, answer, reference, stale)))
        print(arm, body.get("done_reason"), bool(answer), flush=True)
    (OUT/"qwen_budget.json").write_text(json.dumps(rows, indent=2)+"\n")
