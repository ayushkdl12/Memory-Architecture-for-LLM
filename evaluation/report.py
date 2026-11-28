"""Build the evaluation chapter from complete runs, checking all paired question IDs."""
from pathlib import Path
from collections import Counter
import json
import math
import re
import sys
from statistics import mean, median
from itertools import chain

ROOT = Path(__file__).resolve().parent
partial = "--partial" in sys.argv

def rows(name):
    return [json.loads(line) for line in (ROOT/name).read_text().splitlines()]

def percent(a,b):
    return f"{100*a/b:.1f}%"

def table(title, headers, body):
    md.extend(["", "### "+title, "", "| "+" | ".join(headers)+" |",
               "|"+ "---|"*len(headers)])
    tex.extend([r"\begin{table}[htbp]\centering\small", r"\caption{"+title+"}",
                r"\begin{tabular}{l"+"r"*(len(headers)-1)+"}",r"\toprule"])
    def texrow(row):
        return " & ".join(str(v).replace("%", r"\%").replace("_",r"\_") for v in row) + r" \\"
    tex.extend([texrow(headers),r"\midrule"])
    for row in body:
        md.append("| "+" | ".join(map(str,row))+" |")
        tex.append(texrow(row))
    tex.extend([r"\bottomrule\end{tabular}\end{table}",""])

def paragraph(text):
    md.extend(["",text])
    tex.extend(["",text.replace("%",r"\%").replace("_",r"\_"),""])

def section(title):
    md.extend(["","## "+title])
    tex.append(r"\section{"+title+"}")

def phase_summary(subset, gold_ids):
    metrics=[]
    for r in subset:
        valid=gold_ids[r["id"]]
        if not valid:
            continue
        retrieved=set()
        first=0
        for rank, labels in enumerate(r["evidence_by_atom"][:8],1):
            linked={f"D{int(a)}:{int(b)}" for a,b in re.findall(r"D:?(\d+):(\d+)",str(labels))}
            retrieved.update(linked)
            if not first and valid & linked:
                first=rank
        metrics.append((len(valid&retrieved)/len(valid),bool(first),1/first if first else 0))
    return [f"{mean(v):.3f}" for v in zip(*metrics)]

md=["# Memory agent evaluation"]
tex=[]
section("Synthetic cross-session recall")
syn=rows("synthetic/test_results.jsonl")
assert len(syn)==150 and {x["id"] for x in syn}==set(range(150))
paragraph("A 15-case pilot preceded a held-out set of 150 scenarios generated from five templates with different names and numeric identifiers. Each question was asked without conversation history. Real Ollama extraction fed the temporal manager, retrieval engine and prompt builder. All three answering conditions used Llama 3.2 3B locally. Answers had to contain the full current value and omit the superseded value. This automatic test measures exact fact recall on short templated dialogues.")
data=[]
for key in ["update","recall","clutter","All"]:
    sub=[x for x in syn if key=="All" or x["group"]==key]
    data.append([key.capitalize(),len(sub)]+[sum(x["correct"][k] for x in sub) for k in ["stateless","vector","memory"]])
table("Correct answers on synthetic scenarios",["Group","Cases","Stateless","Raw vector","Memory"],data)
vector_only=sum(x["correct"]["vector"] and not x["correct"]["memory"] for x in syn)
memory_only=sum(x["correct"]["memory"] and not x["correct"]["vector"] for x in syn)
n=vector_only+memory_only
p=min(1,2*sum(math.comb(n,i) for i in range(min(vector_only,memory_only)+1))/(2**n))
paragraph(f"The raw vector condition answered {vector_only} cases correctly where the memory agent failed. The reverse occurred in {memory_only} cases (two-sided exact McNemar p = {p:.4f}). Repeated templates limit generalization beyond this set. The agent met the overall 75% recall target but missed the 80% target for changed facts. It received the expected string in 139 of 150 prompts. A correct stored value alone did not guarantee that the final answer used it.")
paragraph("Case 0 illustrates a successful employer update from Fern 521 to Dune 590. The memory agent answered Dune 590. In case 6, the project name changed from Kestrel 926 to Pine 909. The new value reached the prompt, but the agent answered Kestrel 926. The logged data establish the failure after context inclusion. They do not identify which prompt feature caused it.")
ablation=rows("synthetic/ablation_results.jsonl")
if len(ablation)==50 or not partial:
    assert len(ablation)==50 and {r["id"] for r in ablation}=={r["id"] for r in syn if r["group"]=="update"}
    paragraph(f"In a separate paired ablation, each of the 50 update scenarios was extracted once for both conditions. Keeping the shortlist fixed and filtering closed records changed {sum(r['changed_prompt'] for r in ablation)} prompts. The model answered {sum(r['correct']['unfiltered'] for r in ablation)}/50 correctly with historical versions eligible and {sum(r['correct']['active'] for r in ablation)}/50 with the active filter. Extraction was rerun for this experiment, so its totals can differ from the main comparison.")
else:
    paragraph("The paired version-filter ablation is still running.")
section("LoCoMo-MC10")
base=rows("locomo/predictions.jsonl")
replay=rows("locomo/replay_predictions.jsonl")
expected={r["id"] for r in base}
assert len(expected)==len(base)==1986
if partial:
    finished = {r["id"] for r in replay if r["phase"]=="after"}
    base = [r for r in base if r["id"] in finished]
    expected = finished
    paragraph(f"Interim results cover {len(finished)} paired questions in completed conversations.")
for phase in ["before","after"]:
    phase_rows=[r for r in replay if r["phase"]==phase]
    assert len(phase_rows)==len(expected) and {r["id"] for r in phase_rows}==expected
paragraph("Official ten-choice questions were matched by ID within each completed conversation. The raw baseline embedded dated dialogue turns. The atom replay built a separate PostgreSQL transaction per conversation using the importer’s deterministic mode, which uses the dataset’s gold observations and event summaries. No answer choices or QA labels entered ingestion. The model selected an answer using the actual temporal, ranking and prompt-building services. This replay measures the supplied-observation import path. It does not score raw-dialogue LLM extraction.")
paragraph("The first condition scored active atoms immediately after ingestion. The second applied score-based and idle retention with a clock three days after the run. The importer supplied historical session activity dates and fresh atom validity timestamps. Access counts and retrieval logs from test questions were rolled back before retention. This experiment assesses a specific idle-state policy and does not reconstruct a historical deployment.")
types=sorted({r["type"] for r in base})
out=[]
for name in ["Overall",*types]:
    sub=[r for r in base if name=="Overall" or r["type"]==name]
    score=lambda data:percent(sum(r['prediction']==r['gold'] for r in data),len(data))
    out.append([name.replace("_"," "),len(sub),score(sub)]+[
        score([r for r in replay if r['phase']==phase and (name=="Overall" or r["type"]==name)])
        for phase in ["before","after"]])
table("LoCoMo answer accuracy",["Question type","Questions","Raw turns","Before","After"],out)
paired = {phase:{r["id"]:r for r in replay if r["phase"]==phase} for phase in ["before","after"]}
inventory={}
for phase, indexed in paired.items():
    inventory[phase]={r["id"].split("_")[0]:r["active"] for r in indexed.values()}
gains=losses=0
for qid,before in paired["before"].items():
    after=paired["after"][qid]
    old=before["gold"]==before["prediction"]
    new=after["gold"]==after["prediction"]
    gains+=new and not old
    losses+=old and not new
paragraph(f"The paired conversations contained {sum(inventory['before'].values())} eligible atoms before the retention pass and {sum(inventory['after'].values())} afterwards. On identical questions, {gains} answers changed from incorrect to correct and {losses} changed from correct to incorrect. In conversation 26, {inventory['after']['conv-26']} of {inventory['before']['conv-26']} active atoms remained eligible after the new policy.")
gold={}
raw=json.loads((ROOT.parent/"data/locomo10.json").read_text())
for c in raw:
    ids={t["dia_id"] for v in c["conversation"].values() if isinstance(v,list) for t in v}
    for i,q in enumerate(c["qa"]):
        gold[f'{c["sample_id"]}_q{i}']={f"D{int(a)}:{int(b)}" for a,b in re.findall(r"D:?(\d+):(\d+)",str(q.get("evidence",[])))} & ids
raw_evidence = [dict(id=r["id"], evidence_by_atom=[[turn] for turn in r["retrieved"]]) for r in base]
table("Evidence retrieval in eight candidates",["Condition","Recall","Hit rate","MRR"],
      [["Raw turns",*phase_summary(raw_evidence,gold)]]+[[phase.capitalize(),*phase_summary([r for r in replay if r["phase"]==phase],gold)] for phase in ["before","after"]])
paragraph("Atom evidence is mapped through the dataset’s annotated observation text. Event summaries without annotated turn IDs cannot receive evidence credit. Retrieval metrics are macro averages over questions with resolvable gold evidence and are truncated at eight. The atom and raw-turn indexes contain different units. The original stored snapshot of conversation 26 had only one eligible atom and answered 49/199 correctly. Its original ingestion mode was unverified.")
md.append("\n[LoCoMo-MC10 question file, revision 7d59a04](https://huggingface.co/datasets/Percena/locomo-mc10/tree/7d59a04/transformed)")
tex.append(r"Question file: \href{https://huggingface.co/datasets/Percena/locomo-mc10/tree/7d59a04/transformed}{LoCoMo-MC10, revision 7d59a04}.")
section("Latency and storage")
perf=json.loads((ROOT/"performance/results.json").read_text())["results"]
table("Warm retrieval on the local machine",["Atoms","Median ms","p95 ms","SQL MiB","Index MiB"],
      [[r["size"],f'{r["median_ms"]:.1f}',f'{r["p95_ms"]:.1f}',f'{r["postgres_table_and_indexes_bytes"]/2**20:.2f}',f'{r["numpy_files_bytes"]/2**20:.2f}'] for r in perf])
times=sorted(chain.from_iterable(r["extraction_seconds"] for r in syn))
paragraph(f"Each store size used five warm-up queries and twenty timed queries. Timings include query embedding, NumPy search, SQL filtering, logging and prompt assembly. Index construction and answer generation were excluded. Corpus vectors were synthetic 384-dimensional clusters around five real query embeddings. The PostgreSQL measurement covers the atom table and its indexes. The local machine also ran other evaluation workloads. Warm retrieval stayed below the two-second target. Median extraction across {len(times)} synthetic turns was {median(times):.1f} seconds (nearest-rank p95 {times[math.ceil(.95*len(times))-1]:.1f} seconds), exceeding the three-second target.")
section("Document study")
qa=rows("study/public_qa_holdout_results.jsonl" if partial else "study/public_qa_holdout_verified_results.jsonl")
if partial:
    paragraph("The interim QA table uses the original held-out run, before the additional citation verifier.")
assert len(qa)==24 and len({r["id"] for r in qa})==24
out=[]
for d in ["qasper","hotpot"]:
    sub=[r for r in qa if r["dataset"]==d]
    out.append([d.upper(),len(sub),sum(r["exact"] for r in sub),f'{mean(r["f1"] for r in sub):.3f}'])
table("Held-out document question answering",["Dataset","Questions","Exact matches","Token F1"],out)
paragraph("The development slice used rows 0 through 11. The held-out slice used rows 12 through 23 of QASPER test and HotpotQA distractor validation. Each QASPER paper contributed its first question. Each HotpotQA upload combined the provided candidate articles into one document. Responses were scored against references using normalized exact match and token overlap. These small slices are diagnostic and are not full-dataset leaderboard evaluations.")
paragraph("The final held-out run abstained on 8/12 QASPER questions and 7/12 HotpotQA questions. An abstention represents insufficient selected evidence or rejection by the verifier and can occur even when the full document contains an answer. The browser workflow supports document upload, cited answers, extractive notes, three quiz formats, and saving source excerpts as personal memories. A separate authored document exercised all six API cases. It correctly answered the container count and abstained on a missing phone number. One short-answer key named the correct color but also claimed the answer was absent, contradicting its own citation. This illustrates a remaining quiz-quality error. Source IDs bind citations to real sentences. Whether a cited sentence actually supports the model’s claim requires semantic judgment. Two independent human ratings of quiz quality and cross-session consistency remain outstanding.")
md.append("\n[QASPER](https://huggingface.co/datasets/allenai/qasper) · [HotpotQA](https://huggingface.co/datasets/hotpotqa/hotpot_qa) · [Reproduction instructions](README.md)")
tex.append(r"Dataset distributions: \href{https://huggingface.co/datasets/allenai/qasper}{QASPER} and \href{https://huggingface.co/datasets/hotpotqa/hotpot_qa}{HotpotQA}.")
(ROOT/"REPORT.md").write_text("\n".join(md)+"\n")
(ROOT/"results.tex").write_text("\n".join(tex)+"\n")
