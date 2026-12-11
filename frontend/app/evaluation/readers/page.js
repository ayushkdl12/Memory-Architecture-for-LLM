"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import WorkspaceNav from "../../WorkspaceNav";
import styles from "../results.module.css";

const datasets = {locomo:"LoCoMo-MC10", longmemeval:"LongMemEval oracle", correction:"Corrected facts"};
const arms = {none:"No memory", vector:"Vector memory", architecture:"Memory architecture"};

export default function ReaderComparison() {
  const [rows, setRows] = useState([]);
  const [error, setError] = useState("");
  const [dataset, setDataset] = useState("locomo");
  const [index, setIndex] = useState(0);
  const [arm, setArm] = useState("architecture");
  useEffect(() => {
    fetch("/local-reader-results.json", { cache: "no-store" }).then(r => {
      if (!r.ok) throw Error("The local model results are unavailable.");
      return r.json();
    }).then(setRows).catch(e => setError(e.message));
  }, []);
  const batch = rows.filter(r => r.dataset === dataset);
  const models = [...new Set(batch.map(r => r.model))];
  const ids = [...new Set(batch.map(r => r.case))];
  const selected = batch.filter(r => r.case === ids[index] && r.arm === arm);
  const item = selected[0];
  return <div className="app"><WorkspaceNav/><main className={styles.page}>
    <header><Link href="/evaluation">Back to evaluation</Link><h1>Local model comparison</h1>
      <p>Each model answers the same questions with the same retrieved context in each memory condition.</p></header>
    {error && <p role="alert">{error}</p>}
    {!rows.length && !error && <p role="status">Loading predictions…</p>}
    {!!rows.length && <><section><label>Benchmark <select value={dataset} onChange={e => {setDataset(e.target.value); setIndex(0);}}>
      {Object.entries(datasets).map(([id,label]) => <option key={id} value={id}>{label}</option>)}</select></label>
      <h2>{dataset === "longmemeval" ? "Mean token F1" : "Correct answers"} · {ids.length} questions</h2>
      <div className={styles.scroll}><table><thead><tr><th>Answer model</th>{Object.values(arms).map(v => <th key={v}>{v}</th>)}</tr></thead>
        <tbody>{models.map(model => <tr key={model}><th scope="row">{model}</th>{Object.keys(arms).map(a => {
          const subset = batch.filter(r => r.model === model && r.arm === a);
          return <td key={a}>{dataset === "longmemeval" ? (subset.reduce((s,r) => s+r.f1,0)/subset.length).toFixed(3) :
            subset.filter(r => r.correct).length+" / "+subset.length}</td>;
        })}</tr>)}</tbody></table></div>
      <p>{dataset === "locomo" ? "One sampled question per available conversation and category. The architecture uses dataset-supplied observations and events." :
          dataset === "longmemeval" ? "Seven evidence-session examples. Word overlap can give a valid paraphrase a low score. The stored question text omits the original question date." :
          "Six scripted updates. Correct answers include the current value and omit the old one."}</p>
      {dataset !== "locomo" && <p>Qwen3 shares the 96-token budget between reasoning and its final answer. It returned {batch.filter(r => r.model === "qwen3:4b" && r.answer).length} nonempty final answers in {batch.filter(r => r.model === "qwen3:4b").length} requests here. Empty replies score zero.</p>}
    </section><section><h2>Compare individual answers</h2>
      <label>Question <select value={index} onChange={e => setIndex(Number(e.target.value))}>{ids.map((id,i) => <option key={id} value={i}>{id}</option>)}</select></label>
      <label>Memory condition <select value={arm} onChange={e => setArm(e.target.value)}>{Object.entries(arms).map(([id,v]) => <option key={id} value={id}>{v}</option>)}</select></label>
      {item && <><p style={{whiteSpace:"pre-line"}}>{item.question}</p><p><strong>Reference</strong> · {item.reference}</p>
        <details><summary>Injected context</summary><p style={{whiteSpace:"pre-wrap"}}>{item.context || "Empty context"}</p></details>
        {selected.map(r => <article key={r.model}><h3>{r.model}</h3><p>{r.answer || "(Empty response)"}</p></article>)}</>}
    </section></>}
  </main></div>;
}
