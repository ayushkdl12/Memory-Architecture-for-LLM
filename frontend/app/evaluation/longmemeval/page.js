"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import WorkspaceNav from "../../WorkspaceNav";
import MemoryInspector, {ModePicker, modes} from "../../MemoryInspector";
import styles from "../results.module.css";

function mean(values) {
  return values.length ? (values.reduce((a,b)=>a+b,0)/values.length).toFixed(3) : "—";
}

export default function LongMemEval() {
  const [data,setData] = useState(null);
  const [error,setError] = useState("");
  const [selected,setSelected] = useState(0);
  const [mode,setMode] = useState("architecture");
  useEffect(()=>{
    fetch("/longmemeval-pilot.json",{cache:"no-store"}).then(r=>{
      if (!r.ok) throw Error("LongMemEval results are unavailable.");
      return r.json();
    }).then(setData).catch(e=>setError(e.message));
  },[]);
  const item = data?.cases[selected];
  const arm = item?.arms[mode];
  const byId = new Map(arm?.store.map(r=>[r.id,r]));
  return <div className="app"><WorkspaceNav/><main className={styles.page}>
    <header><Link href="/evaluation">Back to evaluation</Link><h1>LongMemEval</h1>
      <p>Same-question comparison on the official evidence-session histories.</p></header>
    {error && <p role="alert">{error}</p>}
    {!error && !data && <p>Loading results…</p>}
    {item && <>
      <section><h2>Oracle pilot · {data.cases.length} of {data.planned} cases</h2>
        <div className={styles.scroll}><table><thead><tr><th>System</th><th>Exact matches</th><th>Token F1</th><th>Evidence session recall@8</th></tr></thead>
          <tbody>{modes.map(([id,name])=>{
            const values=data.cases.map(c=>c.arms[id]);
            return <tr key={id}><th scope="row">{name}</th><td>{values.filter(a=>a.exact).length}/{values.length}</td>
              <td>{mean(values.map(a=>a.f1))}</td><td>{mean(values.map(a=>a.recall).filter(v=>v!=null))}</td></tr>;
          })}</tbody></table></div>
        <p>First question per type, with abstention as a separate group. Exact match and token overlap are local lexical scores and can miss valid paraphrases. Session recall uses labeled evidence sessions; the oracle release already removes distractor sessions. These scores cover this pilot only.</p></section>
      <section><h2>Inspect a response</h2>
        <div className={styles.filters}><label htmlFor="pilot-question">Question</label>
          <select id="pilot-question" value={selected} onChange={e=>setSelected(Number(e.target.value))}>
            {data.cases.map((c,i)=><option key={c.id} value={i}>{c.category} · {c.id}</option>)}</select></div>
        <h3>{item.question}</h3><p><strong>Reference</strong> · {String(item.reference)}</p>
        <ModePicker mode={mode} onChange={setMode}/>
        <article aria-live="polite"><h3>{modes.find(([id])=>id===mode)[1]} response</h3><p>{arm.answer}</p></article>
        <MemoryInspector key={item.id+mode} mode={mode} stored={arm.store}
          candidates={arm.retrieved.map(id=>byId.get(id))} context={arm.context} query={item.question}/>
      </section>
      <section><h2>Knowledge graph</h2>
        <p>Interactive graph of the 7 LongMemEval oracle questions, evidence sessions, extracted active memory atoms, and retrieved candidates.</p>
        <div style={{ height: 520, marginTop: 12 }}>
          <iframe
            src="/knowledge-graph/index.html?dataset=longmemeval"
            title="LongMemEval Knowledge Graph"
            style={{ width: "100%", height: "100%", border: "1px solid #e4e8f0", borderRadius: 12, background: "#ffffff" }}
          />
        </div>
      </section>
      <section><h2>Protocol</h2><p>Each memory system ingests the same dated, speaker-labeled exchanges in chronological order. The architecture uses live extraction and temporal updating. All three answer with Llama 3.2 3B, temperature 0, seed 42 and the same question date, instructions and 768-byte maximum memory context. Reference answers and evidence labels enter scoring only.</p>
        <a href="/longmemeval-pilot.json" download>Download responses and traces</a> · <a href="https://github.com/xiaowu0162/LongMemEval">Official benchmark</a></section>
    </>}
  </main></div>;
}
