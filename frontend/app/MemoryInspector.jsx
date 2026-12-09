"use client";

export const modes = [["none", "No memory"], ["vector", "Vector memory"], ["architecture", "Memory architecture"]];

export function ModePicker({mode, onChange, disabled=false}) {
  return <div className="mode-picker" role="group" aria-label="Memory system">
    {modes.map(([id,name]) => <button key={id} type="button" disabled={disabled}
      aria-pressed={mode === id} onClick={()=>onChange(id)}>{name}</button>)}
  </div>;
}

function Items({label, items, open}) {
  return <details open={open}><summary>{label} · {items.length}</summary>
    {items.length ? <ol>{items.map(item => <li key={item.id}>
      <small>{item.kind || "Session excerpt"} · {item.source}</small>
      <p>{item.text}</p>
      {item.source_quote && <blockquote>{item.source_quote}</blockquote>}
      {item.attribute && <small>{item.subject} / {item.attribute} · {item.value}</small>}
    </li>)}</ol> : <p>No items.</p>}
  </details>;
}

export default function MemoryInspector({mode, stored, candidates, context, query}) {
  if (mode === "none") return <p className="inspector-note">0 active atoms · 0 retrieved items. The model receives the current request without conversation memory.</p>;
  return <div className="memory-inspector">
    <Items label={mode === "vector" ? "Available session excerpts" : "Active memory atoms"} items={stored} />
    {query && <p className="inspector-note">Retrieval for “{query}”</p>}
    <Items label="Retrieved in rank order" items={candidates} open />
    {context != null && <details><summary>Exact memory context sent</summary><pre>{context || "Empty context"}</pre></details>}
  </div>;
}
