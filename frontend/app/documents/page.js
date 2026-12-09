"use client";

import WorkspaceNav from "../WorkspaceNav";
import { useEffect, useState } from "react";
import { api, createAtom } from "../lib/api";
import styles from "./study.module.css";

export default function Documents() {
  const [docs, setDocs] = useState([]);
  const [doc, setDoc] = useState("");
  const [question, setQuestion] = useState("");
  const [quizType, setQuizType] = useState("short answer");
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState([]);
  const [busy, setBusy] = useState(true);
  const [mode, setMode] = useState("ask");
  const [filter, setFilter] = useState("");
  const selected = docs.find(row => row.doc_id === doc);
  const visible = docs.filter(row => row.filename.toLowerCase().includes(filter.trim().toLowerCase()));

  function selectDocument(id) {
    setDoc(id);
    setQuestion("");
    setSaved([]);
    setResult(null);
    setError("");
  }
  useEffect(() => {
    api("/documents").then(rows => {
      setDocs(rows);
      setDoc(rows[0]?.doc_id || "");
    }).catch(e => setError(e.message)).finally(() => setBusy(false));
  }, []);

  async function run(action) {
    setBusy(true);
    setError("");
    setResult(null);
    setSaved([]);
    try { await action(); } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  function upload(file) {
    if (!file) return;
    run(async () => {
      const body = new FormData();
      body.append("file", file);
      const row = await api("/documents/upload", { method: "POST", json: false, body });
      setDocs(await api("/documents"));
      setFilter("");
      selectDocument(row.doc_id);
    });
  }

  function study(mode) {
    run(async () => {
      const response = await api(`/documents/${doc}/study`, {
        method: "POST",
        body: JSON.stringify({ mode, question: mode === "ask" ? question : "", quiz_type: quizType })
      });
      setResult({ ...response, mode });
    });
  }

  async function remember(item, index) {
    setBusy(true);
    setError("");
    try {
      await createAtom({
        memory_type: "FACT", category: "study", subject: "document/" + doc,
        attribute: "excerpt/" + item.quote, value: item.quote,
        content: result.filename + ", passage " + item.passage + ": " + item.quote,
        priority: "MEDIUM", confidence_score: 1
      });
      setSaved(previous => [...previous, index]);
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  return <div className="app"><WorkspaceNav /><main className={styles.page}>
    <header><h1>Documents</h1></header>
    <div className={styles.layout}>
      <aside className={styles.library} aria-label="Document library">
        <h2>Library <small>{docs.length}</small></h2>
        <label className={styles.upload}>＋ Upload a file<input disabled={busy} type="file"
          accept=".pdf,.md,.txt,.csv,.json,.py,.js,.sql"
          onChange={e => { upload(e.target.files[0]); e.target.value = ""; }} /></label>
        {docs.length > 0 && <input type="search" aria-label="Search files" placeholder="Search files…" value={filter}
          onChange={e => setFilter(e.target.value)} />}
        <div className={styles.files}>{visible.map(row => <button key={row.doc_id}
          aria-pressed={doc === row.doc_id} disabled={busy} onClick={() => selectDocument(row.doc_id)}>
          <span>{row.filename}</span><small>{row.char_count.toLocaleString()} characters</small>
        </button>)}</div>
        {filter && !visible.length && <p>No matching files.</p>}
      </aside>
      <section className={styles.workspace}>
        {selected ? <>
          <h2>{selected.filename}</h2>
          {selected.preview && <details className={styles.preview}><summary>Preview source text</summary><p>{selected.preview}</p></details>}
          <div className={styles.tools} role="group" aria-label="Study tools">
            {[["ask","Ask"],["notes","Notes"],["quiz","Quiz"]].map(([id,label]) =>
              <button key={id} disabled={busy} aria-pressed={mode === id} onClick={() => {
                if (mode !== id) { setMode(id); setResult(null); setSaved([]); setError(""); }
              }}>{label}</button>)}
          </div>
          <form onSubmit={e => { e.preventDefault(); study(mode); }}>
            {mode === "ask" && <label>Question about this file<textarea rows={3} placeholder="What would you like to find?"
              disabled={busy} value={question} onChange={e => setQuestion(e.target.value)} maxLength={2000} /></label>}
            {mode === "quiz" && <label>Quiz format<select disabled={busy} value={quizType} onChange={e => setQuizType(e.target.value)}>
              {["short answer","multiple choice","true or false"].map(v => <option key={v}>{v}</option>)}
            </select></label>}
            <button disabled={busy || (mode === "ask" && !question.trim())}>
              {{ask:"Ask document",notes:"Generate study notes",quiz:"Generate quiz"}[mode]}</button>
          </form>
        </> : !busy && <><h2>Study your first document</h2><p>Upload a PDF, text file, or source file to ask questions, review passages, or build a quiz.</p></>}
        <div role="status">{busy && "Working…"}</div>{error && <p role="alert">{error}</p>}
        {result && <section><h2>{{ask:"Answer",notes:"Study notes",quiz:"Practice quiz"}[result.mode]}</h2>
        {!result.items.length && <p>No supporting passage found.</p>}
        {result.items.map((item, i) => <article key={i}>
          {item.question && <h3>{item.question}</h3>}
          {item.choices.length > 0 && <ol type="A">{item.choices.map(v => <li key={v}>{v}</li>)}</ol>}
          <details open={result.mode !== "quiz"}><summary>Answer and evidence</summary>
            <p>{item.answer}</p><blockquote>{item.quote}</blockquote><small>Passage {item.passage}</small>
            <p><button disabled={busy || saved.includes(i)} onClick={() => remember(item, i)}>
              {saved.includes(i) ? "Saved to memory" : "Remember source excerpt"}
            </button></p>
          </details>
        </article>)}
      </section>}
      </section>
    </div>
  </main></div>;
}
