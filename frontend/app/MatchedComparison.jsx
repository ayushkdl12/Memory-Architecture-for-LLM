"use client";
import {useState} from "react";
import {api} from "./lib/api";

const labels = {none:"No memory",raw:"Raw excerpts",atoms:"Active atoms",hybrid:"Atoms and excerpts"};

export default function MatchedComparison({sessionId}) {
  const [question,setQuestion] = useState("");
  const [result,setResult] = useState(null);
  const [error,setError] = useState("");
  const [busy,setBusy] = useState(false);
  async function run(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setResult(null);
    try {
      setResult(await api(`/sessions/${sessionId}/compare`,{method:"POST",body:JSON.stringify({question:question.trim()})}));
    } catch(e) {setError(e.message);} finally {setBusy(false);}
  }
  return <details><summary>Compare responses on the same chat</summary>
    <p>Replay the latest six user turns with the same question and memory allowance. Each system answers without web search or additional chat history. A replay can take several minutes.</p>
    <form onSubmit={run}><label>Comparison question <input value={question} onChange={e=>setQuestion(e.target.value)} maxLength={4000}/></label>
      <button disabled={busy || !question.trim()}>{busy ? "Comparing…" : "Run comparison"}</button></form>
    {error && <p role="alert">{error}</p>}
    {result && <div aria-live="polite"><p>{result.source_turns} source turns</p>
      {Object.entries(result.results).map(([id,r])=><article key={id}><h4>{labels[id]}</h4><p>{r.answer}</p>
        <details><summary>Answer context</summary><pre>{r.context || "Empty"}</pre></details></article>)}</div>}
  </details>;
}
