"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import MemoryInspector, {ModePicker, modes} from "../MemoryInspector";
import WorkspaceNav from "../WorkspaceNav";
import styles from "./results.module.css";

const systems = ["No memory", "Vector memory", "Memory architecture"];
const groups = ["All questions", "Non-adversarial", "adversarial", "multi_hop", "open_domain", "single_hop", "temporal_reasoning"];
const label = s => s.replaceAll("_", " ");
function subset(rows, group) {
  if (group === groups[0]) return rows;
  if (group === groups[1]) return rows.filter(row => row.type !== "adversarial");
  return rows.filter(row => row.type === group);
}
function score(rows, arm) {
  const correct = rows.filter(row => row.predictions[arm] === row.gold).length;
  return rows.length ? (100 * correct / rows.length).toFixed(1) + "%" : "—";
}

export default function Evaluation() {
  const [traces, setTraces] = useState(null);
  const [traceError, setTraceError] = useState("");
  const [report, setReport] = useState(null);
  const [summary, setSummary] = useState(null);
  const rows = report?.questions ?? [];
  const [error, setError] = useState("");
  const [group, setGroup] = useState(groups[0]);
  const [pairedGroup, setPairedGroup] = useState(groups[0]);
  const [arm, setArm] = useState(2);
  const [conversation, setConversation] = useState("");
  const [onlyDisagreements, setOnlyDisagreements] = useState(false);
  const [index, setIndex] = useState(0);
  useEffect(() => {
    fetch("/locomo-traces.json", { cache: "no-store" }).then(r=>{if(!r.ok) throw Error("Historical traces unavailable.");return r.json();}).then(setTraces).catch(e=>setTraceError(e.message));
    fetch("/locomo-comparison.json", { cache: "no-store" }).then(response => {
      if (!response.ok) throw Error("Evaluation data unavailable. Run the comparison exporter.");
      return response.json();
    }).then(setReport).catch(e => setError(e.message));
    fetch("/phase3b-to-6-summary.json", { cache: "no-store" }).then(r => r.ok ? r.json() : null).then(setSummary).catch(() => {});
  }, []);
  const conversations = [...new Set(rows.map(r => r.id.split("_q")[0]))];
  const activeConversation = conversation || conversations[0];
  const filtered = subset(rows, group).filter(r =>
    r.id.split("_q")[0] === activeConversation &&
    (!onlyDisagreements || new Set(r.predictions).size > 1));
  const row = filtered[index];
  const trace = traces?.cases[row?.id];
  const turns = traces?.sessions[activeConversation];
  return <div className="app"><WorkspaceNav/><main className={styles.page}>
    <header><small>LoCoMo-MC10 · Saved Replay · Supplied Observations &amp; Events</small><h1>Memory evaluation</h1>
      <p>Compare three ways of answering {rows.length ? rows.length.toLocaleString() : "1,986"} ten-choice questions across {conversations.length || 10} conversations with Llama 3.2 3B (10-choice exact match).</p><Link href="/evaluation/phase3b">Phases 3B–6 summary, ablations &amp; scale</Link> · <Link href="/evaluation/controlled">View the controlled free-response experiment</Link> · <Link href="/evaluation/longmemeval">LongMemEval results and memory traces</Link> · <Link href="/evaluation/grounding">Corrected facts pilot</Link> · <Link href="/evaluation/readers">Compare local answer models</Link></header>
    {summary && <>
      <section><h2>All Project Benchmarks &amp; Phases 3A–6 Results</h2>
        <p>Verified results across development replays, ablations, scale benchmarks, and reconciled external benchmarks. <Link href="/evaluation/phase3b">Open full Phases 3B–6 details →</Link></p>
        <div className={styles.scroll}><table><thead><tr><th>Study / Benchmark</th><th>No memory</th><th>Vector memory</th><th>Memory architecture</th><th>Architecture + quotes</th></tr></thead><tbody>
          <tr><th scope="row">Phase 3A Development (30 cases)</th><td>{summary.phase3a_development.scores.stateless}/30</td><td>{summary.phase3a_development.scores.vector}/30</td><td>{summary.phase3a_development.scores.memory}/30</td><td>{summary.phase3a_development.scores.memory_quotes}/30</td></tr>
          <tr><th scope="row">Phase 3B 150-Case Development Replay</th><td>{summary.phase3b_150_development.scores_out_of_150.stateless}/150</td><td>{summary.phase3b_150_development.scores_out_of_150.vector}/150</td><td>{summary.phase3b_150_development.scores_out_of_150.memory}/150</td><td>{summary.phase3b_150_development.scores_out_of_150.memory_quotes}/150</td></tr>
          <tr><th scope="row">LoCoMo-MC10 ({summary.locomo_reconciliation.expected_questions.toLocaleString()} questions)</th><td>{summary.locomo_reconciliation.overall_correct.closed_book} ({(100*summary.locomo_reconciliation.overall_accuracy.closed_book).toFixed(1)}%)</td><td>{summary.locomo_reconciliation.overall_correct.raw_turns} ({(100*summary.locomo_reconciliation.overall_accuracy.raw_turns).toFixed(1)}%)</td><td>{summary.locomo_reconciliation.overall_correct.before} ({(100*summary.locomo_reconciliation.overall_accuracy.before).toFixed(1)}%) before · {summary.locomo_reconciliation.overall_correct.after} ({(100*summary.locomo_reconciliation.overall_accuracy.after).toFixed(1)}%) after</td><td>—</td></tr>
          <tr><th scope="row">LongMemEval Oracle Pilot (7 cases, F1)</th><td>{summary.longmemeval_and_readers.longmemeval_pilot.arms.none.mean_f1.toFixed(3)} ({summary.longmemeval_and_readers.longmemeval_pilot.arms.none.exact_correct}/7)</td><td>{summary.longmemeval_and_readers.longmemeval_pilot.arms.vector.mean_f1.toFixed(3)} ({summary.longmemeval_and_readers.longmemeval_pilot.arms.vector.exact_correct}/7)</td><td>{summary.longmemeval_and_readers.longmemeval_pilot.arms.architecture.mean_f1.toFixed(3)} ({summary.longmemeval_and_readers.longmemeval_pilot.arms.architecture.exact_correct}/7)</td><td>—</td></tr>
        </tbody></table></div>
        <p><strong>Ablations &amp; Scale:</strong> Active-version filter {summary.ablations.active_version_filtering.active_correct}/{summary.ablations.active_version_filtering.n_cases} vs. {summary.ablations.active_version_filtering.unfiltered_correct}/{summary.ablations.active_version_filtering.n_cases} unfiltered · Warm retrieval median {summary.scale_benchmark.retrieval_scale.map(r => `${r.warm_median_ms} ms @ ${r.active_atoms.toLocaleString()}`).join(", ")} · {summary.longmemeval_and_readers.local_readers.n_rows} local-reader generations verified.</p>
      </section>
    </>}
    {error ? <p role="alert">{error}</p> : !rows.length ? <p role="status">Loading results…</p> : <>
      <section><h2>Answer accuracy</h2>
        <div className={styles.scroll}><table><thead><tr><th>Question set</th><th>Questions</th>{systems.map(s => <th key={s}>{s}</th>)}</tr></thead>
        <tbody>{groups.map(g => {const batch = subset(rows,g); return <tr key={g}><th scope="row">{label(g)}</th><td>{batch.length}</td>{systems.map((s,i) => <td key={s}>{score(batch,i)}</td>)}</tr>;})}</tbody></table></div>
        <p>All adversarial questions have “Not answerable” as the reference answer. The non-adversarial row shows performance on the remaining questions.</p></section>
      <section><h2>What can the choices reveal?</h2>
        <p>Picking the shortest answer gets <strong>{report.choiceDiagnostics.shortestCorrect.toLocaleString()} of {rows.length.toLocaleString()} correct ({(100 * report.choiceDiagnostics.shortestCorrect / rows.length).toFixed(1)}%)</strong> without reading the question or conversation. This diagnostic counts characters after trimming spaces and resolves ties using the original choice order.</p>
        <p>“Not answerable” appears among the choices {report.choiceDiagnostics.abstentionPresent} times and is the reference answer {report.choiceDiagnostics.abstentionCorrect} times. These patterns make overall accuracy a weak measure of conversational memory on its own.</p></section>
      <section><h2>Evidence retrieval</h2>
        <div className={styles.scroll}><table><thead><tr><th>System</th><th>Recall@8</th><th>Hit@8</th><th>MRR@8</th></tr></thead><tbody>
        <tr><th scope="row">{systems[0]}</th><td colSpan={3}>No retrieval</td></tr>
        {report.retrieval.map((r,i) => <tr key={i}><th scope="row">{systems[i+1]}</th>{r.metrics.map((value,j)=><td key={j}>{value.toFixed(3)}</td>)}</tr>)}
        </tbody></table></div>
        <p>Across {report.retrieval[0].count.toLocaleString()} questions with identifiable evidence, recall measures how much evidence was found, hit rate measures whether any appeared, and reciprocal rank rewards earlier matches. An atom can cite several turns. Summaries without turn IDs receive no evidence credit.</p></section>
      <section><h2>Paired results</h2>
        <div className={styles.filters}><label>Comparison subset<select aria-label="Comparison subset" value={pairedGroup} onChange={e=>setPairedGroup(e.target.value)}>{Object.keys(report.comparisons).map(g=><option key={g}>{g}</option>)}</select></label></div>
        <p>Each row compares answers to identical questions. The difference is the second system’s accuracy minus the first system’s, in percentage points.</p>
        <div className={styles.scroll}><table><thead><tr><th>First → second</th><th>Only first correct</th><th>Only second correct</th><th>Difference</th><th>95% interval</th></tr></thead>
        <tbody>{report.comparisons[pairedGroup].map(c => <tr key={c.first + "/" + c.second}><th scope="row">{systems[c.first]} → {systems[c.second]}</th><td>{c.firstOnly}</td><td>{c.secondOnly}</td><td>{c.difference.toFixed(1)}</td><td>{c.interval.map(n=>n.toFixed(1)).join(" to ")}</td></tr>)}</tbody></table></div>
        <p>Approximate percentile intervals from 10,000 paired bootstrap draws of whole conversations. With ten conversations, uncertainty about new conversations remains substantial.</p></section>
      <section><h2>Inspect an answer</h2><div className={styles.filters}>

        <label>Question set<select aria-label="Question set" value={group} onChange={e=>{setGroup(e.target.value);setIndex(0);}}>{groups.map(g=><option key={g} value={g}>{label(g)}</option>)}</select></label>
        <label>Conversation<select aria-label="Conversation" value={activeConversation} onChange={e=>{setConversation(e.target.value);setIndex(0);}}>{conversations.map(c=><option key={c}>{c}</option>)}</select></label>
        <label>Question<select aria-label="Question" disabled={!filtered.length} value={index} onChange={e=>setIndex(Number(e.target.value))}>{filtered.map((r,i)=><option key={r.id} value={i}>{r.id}</option>)}</select></label>
      </div><label className={styles.disagreements}><input type="checkbox" checked={onlyDisagreements} onChange={e=>{setOnlyDisagreements(e.target.checked);setIndex(0);}}/>Only questions where answers differ</label>
      <ModePicker mode={modes[arm][0]} onChange={id=>setArm(modes.findIndex(([key])=>key===id))}/>
      {!row && <p>No matching questions in this conversation.</p>}{row && <article aria-live="polite"><h3>{row.question}</h3><p><strong>{systems[arm]}</strong> · {row.predictions[arm] === row.gold ? "Correct" : "Incorrect"}</p><p>{row.choices[row.predictions[arm]] ?? "Invalid model output"}</p><p><strong>Reference answer</strong><br/>{row.choices[row.gold]}</p></article>}
      {traceError && <p role="alert">{traceError}</p>}
      {trace && (arm < 2 ? <MemoryInspector mode={modes[arm][0]} stored={arm ? Object.values(turns) : []}
        candidates={arm ? trace.vector.map(id=>turns[id]).filter(Boolean) : []} query={row.question}/>
        : <div className="memory-inspector"><p>{trace.active} active atoms · {trace.evidence.length} ranked candidates · {trace.injected} included in the prompt.</p>
          <details><summary>Source dialogue for retrieved atoms</summary><ol>{trace.evidence.map((ids,i)=><li key={i}>
            {ids.length ? ids.map(id=><p key={id}>{id} · {turns[id]?.text || "Unresolved source turn"}</p>) : "No annotated source turn"}
          </li>)}</ol></details><p>The historical replay recorded source references and counts. Full atom text is available in the LongMemEval pilot.</p></div>)}
      </section>
      <section><h2>How to interpret the comparison</h2><p>All systems use the same official choices, temperature 0 and seed 42. No memory sees the question and choices alone. Vector memory retrieves eight dated dialogue turns. The architecture uses the dataset’s supplied observations and event summaries, ranked before retention. The earlier retrieval runs used different prompt instructions. These input and prompt differences limit attribution of gains to the architecture alone.</p><a href="/locomo-comparison.json" download>Download matched results (JSON)</a>
        <p>Questions and choices from LoCoMo by Maharana et al., adapted to MC10 by Percena. Local model predictions added. <a href="https://huggingface.co/datasets/Percena/locomo-mc10">Dataset</a> · <a href="https://creativecommons.org/licenses/by-nc/4.0/">CC BY-NC 4.0</a></p></section>
    </>}
  </main></div>;
}
