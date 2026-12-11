"use client";
import Link from "next/link";
import {useEffect,useState} from "react";
import WorkspaceNav from "../../WorkspaceNav";
import styles from "../results.module.css";

const names={none:"No memory",raw:"Raw excerpts",atoms:"Active atoms",hybrid:"Atoms and excerpts"};
export default function Grounding() {
  const [data,setData]=useState(null);
  const [error,setError]=useState("");
  const [index,setIndex]=useState(0);
  useEffect(()=>{
    fetch("/grounding-pilot.json", { cache: "no-store" }).then(r=>{
      if (!r.ok) throw Error("Pilot results are unavailable.");
      return r.json();
    }).then(setData).catch(e=>setError(e.message));
  },[]);
  const row=data?.cases[index];
  return <div className="app"><WorkspaceNav/><main className={styles.page}>
    <header><Link href="/evaluation">Back to evaluation</Link><h1>Corrected facts</h1>
      <p>Four memory strategies answer the same questions after a change in the user’s circumstances.</p></header>
    {error && <p role="alert">{error}</p>}
    {data ? <>
      <section><h2>Matched results · {data.cases.length} conversations</h2>
        <div className={styles.scroll}><table><thead><tr><th>System</th><th>Correct</th><th>Old value mentioned</th><th>New value in prompt</th><th>Median first token</th><th>Median reply</th></tr></thead>
        <tbody>{Object.entries(data.summary).map(([id,s])=><tr key={id}><th scope="row">{names[id]}</th>
          <td>{s.correct}</td><td>{s.stale}</td><td>{s.injected}</td><td>{s.ttft.toFixed(2)} s</td><td>{s.total.toFixed(2)} s</td></tr>)}</tbody></table></div>
        <p>Each question follows two new authored sessions. Correct answers contain the updated value and omit the superseded value. Timings include retrieval and generation. Each arm has a 768-byte context allowance.</p>
      </section>
      <section><h2>Trace a correction</h2><label>Conversation <select value={index} onChange={e=>setIndex(Number(e.target.value))}>
        {data.cases.map((c,i)=><option key={c.id} value={i}>{c.id}</option>)}</select></label>
        <ol>{row.turns.map(t=><li key={t}>{t}</li>)}</ol>
        <h3>{row.question}</h3><p>Expected value · {row.expected}</p>
        <p>New value captured in the correction turn · {row.update_captured?"Yes":"No"}<br/>New value active at query time · {row.update_active?"Yes":"No"}</p>
        {Object.entries(names).map(([arm,name])=><details key={arm}><summary>{name} · {row.results[arm].correct?"Correct":"Incorrect"}</summary>
          <p>{row.results[arm].answer}</p><p><strong>Injected context</strong></p><p style={{whiteSpace:"pre-wrap"}}>{row.results[arm].context || "Empty context"}</p></details>)}
      </section>
      <section><a href="/grounding-pilot.json" download>Download all traces and model fingerprints</a></section>
    </> : !error && <p>Loading results…</p>}
  </main></div>;
}
