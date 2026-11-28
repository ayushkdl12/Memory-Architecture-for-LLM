"use client";

import Link from "next/link";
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
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api("/documents").then(rows => {
      setDocs(rows);
      setDoc(rows[0]?.doc_id || "");
    }).catch(e => setError(e.message));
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
      setDoc(row.doc_id);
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

  return <main className={styles.page}>
    <nav><Link href="/">Chat</Link> · <Link href="/dashboard">Memory</Link></nav>
    <h1>Study a document</h1>
    <fieldset disabled={busy}>
      <label>Upload a document<input type="file" accept=".pdf,.md,.txt,.csv,.json,.py,.js,.sql"
        onChange={e => { upload(e.target.files[0]); e.target.value = ""; }} /></label>
      <label>Document<select value={doc} onChange={e => {setDoc(e.target.value); setResult(null);}}>
        {!docs.length && <option value="">Upload a document to begin</option>}
        {docs.map(row => <option key={row.doc_id} value={row.doc_id}>{row.filename}</option>)}
      </select></label>
      <form onSubmit={e => {e.preventDefault(); study("ask");}}>
        <label>Question<input value={question} onChange={e => setQuestion(e.target.value)} maxLength={2000} /></label>
        <button disabled={!doc || !question.trim()}>Ask document</button>
      </form>
      <label>Quiz format<select value={quizType} onChange={e => setQuizType(e.target.value)}>
        {["short answer", "multiple choice", "true or false"].map(v => <option key={v}>{v}</option>)}
      </select></label>
      <button disabled={!doc} onClick={() => study("quiz")}>Generate quiz</button>
      <button disabled={!doc} onClick={() => study("notes")}>Make notes</button>
    </fieldset>
    <div aria-live="polite">{busy && "Working…"}{error && <p role="alert">{error}</p>}
      {result && <section><h2>{result.filename}</h2>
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
    </div>
  </main>;
}
