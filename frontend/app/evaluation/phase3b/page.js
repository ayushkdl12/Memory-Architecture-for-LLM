"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import WorkspaceNav from "../../WorkspaceNav";
import styles from "../results.module.css";

const ARMS = [
  ["stateless", "No memory"],
  ["vector", "Vector memory"],
  ["memory", "Memory architecture"],
  ["memory_quotes", "Architecture + source quotes"],
];

export default function Phase3BTo6Summary() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    fetch("/phase3b-to-6-summary.json", { cache: "no-store" })
      .then((r) => {
        if (!r.ok) throw Error("Phase 3B–6 summary is unavailable.");
        return r.json();
      })
      .then(setData)
      .catch((e) => setError(e.message));
  }, []);

  const dev150 = data?.phase3b_150_development;
  const p3a = data?.phase3a_development;
  const abl = data?.ablations;
  const scale = data?.scale_benchmark;
  const locomo = data?.locomo_reconciliation;

  return (
    <div className="app">
      <WorkspaceNav />
      <main className={styles.page}>
        <header>
          <Link href="/evaluation">Back to evaluation</Link>
          <h1>Phases 3B–6 · Consolidated Verification</h1>
          <p>
            Verified aggregates across development replays, ablations, scale benchmarks,
            and reconciled external benchmarks. All values load from{" "}
            <code>/phase3b-to-6-summary.json</code>.
          </p>
        </header>

        {error && <p role="alert">{error}</p>}
        {!data && !error && <p role="status">Loading verified summary…</p>}

        {data && (
          <>
            <section>
              <h2>Phase 3B · 150-Case Four-Arm Development Replay</h2>
              <p>{dev150.generalization_note}</p>
              <div className={styles.scroll}>
                <table>
                  <thead>
                    <tr>
                      <th>System</th>
                      <th>Overall / {dev150.n_cases}</th>
                      <th>Update / 50</th>
                      <th>Recall / 50</th>
                      <th>Clutter / 50</th>
                      <th>Archived / {dev150.n_cases}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {ARMS.map(([id, label]) => (
                      <tr key={id}>
                        <th scope="row">{label}</th>
                        <td>{dev150.scores_out_of_150[id]}</td>
                        <td>{dev150.by_group_out_of_50.update[id]}</td>
                        <td>{dev150.by_group_out_of_50.recall[id]}</td>
                        <td>{dev150.by_group_out_of_50.clutter[id]}</td>
                        <td>{dev150.archived_scores_out_of_150[id] ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p>
                <strong>Leakage checks across all 150 cases:</strong>{" "}
                {dev150.leakage_and_integrity_checks.stateless_nonempty_count} non-empty stateless,{" "}
                {dev150.leakage_and_integrity_checks.quote_mismatches_count} quote mismatches,{" "}
                {dev150.leakage_and_integrity_checks.stale_in_memory_ctx_count} stale leaks in memory,{" "}
                {dev150.leakage_and_integrity_checks.stale_in_quotes_ctx_count} stale leaks in quotes.
              </p>
              <p>
                <strong>Paired comparisons:</strong>{" "}
                Memory vs. Vector: {dev150.paired_comparisons.memory_vs_vector.wins} wins /{" "}
                {dev150.paired_comparisons.memory_vs_vector.losses} losses (exact McNemar p ={" "}
                {dev150.paired_comparisons.memory_vs_vector.exact_mcnemar_p}); Quotes vs. Vector:{" "}
                {dev150.paired_comparisons.memory_quotes_vs_vector.wins} wins /{" "}
                {dev150.paired_comparisons.memory_quotes_vs_vector.losses} losses (p ={" "}
                {dev150.paired_comparisons.memory_quotes_vs_vector.exact_mcnemar_p}).
              </p>
              {dev150.failure_taxonomy.memory?.examples?.reader_generation?.length > 0 && (
                <details>
                  <summary>
                    Inspect {dev150.failure_taxonomy.memory.counts.reader_generation} memory-arm
                    reader_generation failures
                  </summary>
                  <ul>
                    {dev150.failure_taxonomy.memory.examples.reader_generation.map((ex) => (
                      <li key={ex.id}>
                        Case {ex.id} ({ex.group}): expected <code>{ex.expected}</code>, got{" "}
                        <code>{ex.answer}</code>
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </section>

            <section>
              <h2>Phase 3A · 30-Case Development Replay ({p3a.model})</h2>
              <p>{p3a.note}</p>
              <div className={styles.scroll}>
                <table>
                  <thead>
                    <tr>
                      {ARMS.map(([id, label]) => (
                        <th key={id}>{label}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      {ARMS.map(([id]) => (
                        <td key={id}>
                          {p3a.scores[id]} / {p3a.n_cases}
                        </td>
                      ))}
                    </tr>
                  </tbody>
                </table>
              </div>
            </section>

            <section>
              <h2>Phase 3B.5 · Ablations &amp; Scale Benchmarks</h2>
              <p>
                <strong>Ordering ablation (30 holdout cases, 768-byte cap):</strong>{" "}
                priority-first {abl.ordering.priority_first_correct}/30 vs. shuffled{" "}
                {abl.ordering.shuffled_correct}/30 ({abl.ordering.contexts_changed} contexts changed).{" "}
                <strong>Retention ablation (+45 days):</strong>{" "}
                off {abl.retention.retention_off_correct}/30 vs. on{" "}
                {abl.retention.retention_on_correct}/30 ({abl.retention.total_archived_atoms} archived).{" "}
                <strong>Active-version filter (50 update cases):</strong>{" "}
                unfiltered {abl.active_version_filtering.unfiltered_correct}/50 vs. active{" "}
                {abl.active_version_filtering.active_correct}/50.
              </p>
              <p>
                <strong>Extraction latency ({scale.chat_model}, n={scale.extraction_latency_ms.n_samples}):</strong>{" "}
                median {scale.extraction_latency_ms.median_ms} ms, p95{" "}
                {scale.extraction_latency_ms.p95_ms} ms.
              </p>
              <div className={styles.scroll}>
                <table>
                  <thead>
                    <tr>
                      <th>Active atoms</th>
                      <th>Index build (ms)</th>
                      <th>Cold query (ms)</th>
                      <th>Warm median (ms)</th>
                      <th>Warm p95 (ms)</th>
                      <th>Postgres bytes</th>
                      <th>NumPy bytes</th>
                    </tr>
                  </thead>
                  <tbody>
                    {scale.retrieval_scale.map((row) => (
                      <tr key={row.active_atoms}>
                        <th scope="row">{row.active_atoms.toLocaleString()}</th>
                        <td>{row.index_build_ms}</td>
                        <td>{row.cold_query_ms}</td>
                        <td>{row.warm_median_ms}</td>
                        <td>{row.warm_p95_ms}</td>
                        <td>{row.postgres_bytes.toLocaleString()}</td>
                        <td>{row.numpy_bytes.toLocaleString()}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>

            <section>
              <h2>Phase 4 · Reconciled LoCoMo-MC10 ({locomo.expected_questions.toLocaleString()} Questions)</h2>
              <p>{locomo.ingestion_note}</p>
              <div className={styles.scroll}>
                <table>
                  <thead>
                    <tr>
                      <th>Condition</th>
                      <th>Correct</th>
                      <th>Accuracy</th>
                      <th>Recall@8</th>
                      <th>Hit@8</th>
                      <th>MRR@8</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[
                      ["closed_book", "No memory"],
                      ["raw_turns", "Vector memory (raw turns)"],
                      ["before", "Structured (before retention)"],
                      ["after", "Structured (after retention)"],
                    ].map(([key, label]) => (
                      <tr key={key}>
                        <th scope="row">{label}</th>
                        <td>{locomo.overall_correct[key]}</td>
                        <td>{(100 * locomo.overall_accuracy[key]).toFixed(1)}%</td>
                        <td>{locomo.retrieval_at_8[key]?.macro_recall_at_8?.toFixed(4) ?? "—"}</td>
                        <td>{locomo.retrieval_at_8[key]?.macro_hit_at_8?.toFixed(4) ?? "—"}</td>
                        <td>{locomo.retrieval_at_8[key]?.macro_mrr_at_8?.toFixed(4) ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p>
                Retention transitions: {locomo.retention_transitions.gained_after_retention} gained,{" "}
                {locomo.retention_transitions.lost_after_retention} lost,{" "}
                {locomo.retention_transitions.kept_correct} kept correct,{" "}
                {locomo.retention_transitions.kept_incorrect} kept incorrect.
              </p>
            </section>

            <section>
              <h2>Pending Independent &amp; Human Studies</h2>
              <ul>
                {data.pending_studies.map((s) => (
                  <li key={s.name}>
                    <strong>{s.name}:</strong> <code>{s.status}</code>
                  </li>
                ))}
              </ul>
              <a href="/phase3b-to-6-summary.json" download>
                Download verified Phase 3B–6 summary (JSON)
              </a>
            </section>
          </>
        )}
      </main>
    </div>
  );
}
