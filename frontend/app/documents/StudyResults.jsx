import { useState } from "react";
import { downloadText } from "../lib/download";
import styles from "./study.module.css";

export default function StudyResults({ result, saved, remember, busy }) {
  const [drafts, setDrafts] = useState({});
  const [checked, setChecked] = useState({});
  const { items, mode, filename } = result;
  const quiz = mode === "quiz";
  const title = {ask:"Answer", notes:"Study notes", quiz:"Practice quiz"}[mode];
  const attempted = Object.keys(checked).length;
  const correct = Object.values(checked).filter(Boolean).length;
  function exportStudy() {
    const content = items.map((item, i) => [
      (i+1) + ". " + (item.question || item.answer),
      ...item.choices.map((option, j) => String.fromCharCode(65+j) + ". " + option),
      quiz && "Answer: " + item.answer,
      "Passage " + item.passage + ": " + item.quote,
    ].filter(Boolean).join("\n"));
    downloadText(filename+"-"+mode, [filename, title, result.query, ...content].filter(Boolean).join("\n\n"));
  }
  return <section>
    <div className={styles.row}><h2>{title}</h2>
      {items.length > 0 && <button onClick={exportStudy}>{quiz ? "Export with answers" : "Export text"}</button>}
    </div>
    {!items.length && <p>No supporting passage found.</p>}
    {quiz && items.length > 0 && <div className={styles.progress}>
      <div className={styles.row}><strong aria-live="polite">{attempted} of {items.length} checked · {correct} correct</strong>
        <button onClick={() => {setDrafts({}); setChecked({});}}>Start over</button></div>
      <progress aria-label="Quiz completion" value={attempted} max={items.length}/>
      <small>Short answers use exact text matching. Compare your answer with the cited passage.</small>
    </div>}
    {items.map((item, i) => {
      const done = i in checked;
      const value = drafts[i] || "";
      const choices = item.choices.length ? item.choices :
        result.format === "true or false" && /^(true|false)[.!]?$/i.test(item.answer.trim()) ? ["True","False"] : [];
      const normalize = s => s.trim().replace(/[.!?]+$/, "").trim().toLowerCase();
      return <article key={i}>
        {quiz && <form onSubmit={e => {
          e.preventDefault();
          if (value.trim()) setChecked(old => ({...old, [i]: item.choices.length ? value === item.answer.trim() : normalize(value) === normalize(item.answer)}));
        }}>
          <fieldset disabled={done}><legend>{i+1}. {item.question}</legend>
            {choices.length ? choices.map((choice,j) => <label key={j}>
              <input type="radio" name={"question-"+i} checked={value === choice}
                onChange={() => setDrafts({...drafts,[i]:choice})}/>{choice}</label>) :
              <input aria-label={"Answer "+(i+1)} placeholder="Your answer" value={value}
                onChange={e => setDrafts({...drafts,[i]:e.target.value})}/>}
          </fieldset>
          {!done && <button disabled={!value.trim()}>Check answer</button>}
          {done && <p role="status"><strong>{checked[i] ? "Correct" : "Review your answer"}</strong></p>}
        </form>}
        {(!quiz || done) && <details open><summary>Answer and evidence</summary>
          <p>{item.answer}</p><blockquote>{item.quote}</blockquote><small>Passage {item.passage}</small>
          <p><button disabled={busy || saved.includes(i)} onClick={() => remember(item, i)}>
            {saved.includes(i) ? "Saved to memory" : "Remember source excerpt"}
          </button></p>
        </details>}
      </article>;
    })}
  </section>;
}
