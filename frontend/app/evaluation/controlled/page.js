"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {ModePicker, modes} from "../../MemoryInspector";
import WorkspaceNav from "../../WorkspaceNav";
import styles from "../results.module.css";

const systems = [
  ["none", "No memory"],
  ["vector", "Vector memory"],
  ["architecture", "Memory architecture"],
];

export default function ControlledEvaluation() {
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [mode,setMode] = useState("architecture");
  const [selected, setSelected] = useState(0);
  const question = result?.questions[selected];
  useEffect(() => {
    fetch("/controlled-summary.json", { cache: "no-store" })
      .then(response => {
        if (!response.ok) throw Error("The controlled evaluation summary is unavailable.");
        return response.json();
      })
      .then(setResult)
      .catch(e => setError(e.message));
  }, []);
  return <div className="app"><WorkspaceNav/><main className={styles.page}>
    <header><Link href="/evaluation">Back to LoCoMo-MC10</Link>
      <h1>Free-response evaluation</h1>
      <p>Three systems answer from the same newly authored conversations using Llama 3.2 3B.</p>
    </header>
    {error && <p role="alert">{error}</p>}
    {!result && !error && <p role="status">Loading results…</p>}
    {result && <>
      <section><h2>Factual performance</h2>
        <p>Each score counts correct responses out of {result.conversations} conversations. The update check requires the current value and rejects answers that repeat the superseded value. The abstention check requires “Unknown” after case and punctuation normalization.</p>
        <div className={styles.scroll}><table><thead><tr>
          <th>System</th><th>Corrected fact</th><th>Unchanged fact</th><th>Missing fact</th><th>Median reply time</th><th>Median ingestion time per conversation</th>
        </tr></thead><tbody>{systems.map(([id, name]) => {
          const s = result.stats[id];
          return <tr key={id}><th scope="row">{name}</th><td>{s.correct.current}</td>
            <td>{s.correct.recall}</td><td>{s.correct.unknown}</td>
            <td>{s.median_seconds.toFixed(2)} s</td><td>{s.median_ingestion_seconds.toFixed(2)} s</td></tr>;
        })}</tbody></table></div>
        <p>Each script has two user messages in separate sessions, followed by five independent requests. Two requests ask for draft replies. Reply time includes retrieval where applicable and model generation for all five requests. Arm order was shuffled within each request. Ingestion was timed separately on the same local machine.</p>
      </section>
      <section><h2>Compare individual answers</h2>
        <div className={styles.filters}><label htmlFor="controlled-question">Question</label>
          <select id="controlled-question" value={selected} onChange={e=>setSelected(Number(e.target.value))}>
            {result.questions.map((q,i)=><option key={q.case+q.kind} value={i}>{q.case} · {q.kind}</option>)}
          </select></div>
        <ModePicker mode={mode} onChange={setMode}/>
        <article aria-live="polite"><h3>{question.question}</h3><p><strong>Reference answer</strong> · {question.reference}</p>
          <p><strong>{modes.find(([id])=>id===mode)[1]}</strong><br/>{question.answers[mode]}</p>
          {mode === "none" ? <p>0 active atoms · 0 retrieved items.</p> : <>
            {mode === "vector" ? <details><summary>Stored session excerpts · {question.sources.length}</summary><ol>{question.sources.map((s,i)=><li key={i}>{s}</li>)}</ol></details> :
              <p>{question.active_atoms} active atoms. This run recorded the count and the injected text.</p>}
            <details open><summary>Exact memory context sent</summary><p style={{whiteSpace:"pre-wrap"}}>{question.contexts[mode] || "Empty context"}</p></details>
          </>}
        </article>
      </section>
      <section><h2>Independent reply review</h2>
        {result.human ? <>
          <p>Average scores from two reviewers on a 1–3 scale.</p>
          <div className={styles.scroll}><table><thead><tr><th>System</th>
            {Object.keys(result.human.exact_agreement).map(d=><th key={d}>{d.replaceAll("_"," ")}</th>)}
          </tr></thead><tbody>{systems.map(([id,name])=><tr key={id}><th scope="row">{name}</th>
            {Object.keys(result.human.exact_agreement).map(d=><td key={d}>{result.human.mean_by_arm[id][d].toFixed(2)}</td>)}</tr>)}
            <tr><th scope="row">Exact agreement</th>{Object.entries(result.human.exact_agreement).map(([d,v])=><td key={d}>{(100*v).toFixed(0)}%</td>)}</tr>
          </tbody></table></div></> :
          <p>Awaiting two independently completed rating sheets. Each reviewer scores anonymized replies for factual consistency, relevance, initiative and professional tone.</p>}
      </section>
      <section><h2>Protocol</h2>
        <p>Vector memory embeds the original user messages with session order. The architecture extracts atoms from the same messages using the live extractor, then applies temporal updating and the application’s retrieval and context services. No memory receives empty context. Each request uses identical instructions, a shared 768-byte memory allowance and a 2,048-token model window. Test requests never enter memory.</p>
        <p>These brief authored scripts measure specific behaviors. Their scores complement the ten-conversation LoCoMo benchmark and have a different denominator.</p>
      </section>
    </>}
  </main></div>;
}
