"use client";

import { useEffect, useState } from "react";

export function HistoryGroups({groups, search, onSelect, selected}) {
  const query = search.trim().toLowerCase();
  return groups.map(group => {
    const name = group.speakers.join(" & ");
    const matchesGroup = (name+" "+group.id+" LoCoMo").toLowerCase().includes(query);
    const sessions = group.sessions.filter(s => matchesGroup || ("Session "+s.number+" "+s.date).toLowerCase().includes(query));
    if (!sessions.length) return null;
    return <details className="dataset-group" key={group.id+Boolean(query)} open={query ? true : undefined}>
      <summary>{name}<small>{group.id} · {group.sessions.length} sessions</small></summary>
      {sessions.map(s => <button key={s.number}
        aria-current={selected?.group.id === group.id && selected.session.number === s.number ? "page" : undefined}
        onClick={() => onSelect({group, session:s})}>Session {s.number}<small>{s.date}</small></button>)}
    </details>;
  });
}

let transcriptRequest;
function getTranscripts() {
  if (!transcriptRequest) {
    transcriptRequest = fetch("/locomo-traces.json").then(response => {
      if (!response.ok) throw Error("Could not load the LoCoMo transcripts.");
      return response.json();
    }).then(data => data.sessions).catch(error => { transcriptRequest = null; throw error; });
  }
  return transcriptRequest;
}

export function Transcript({group, session}) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    getTranscripts().then(rows => {if (active) setData(rows);}).catch(e => {if (active) setError(e.message);});
    return () => { active = false; };
  }, []);
  return <div className="messages dataset-transcript" aria-label="LoCoMo transcript">
    <header><h1>{group.speakers.join(" & ")}</h1>
      <p>Session {session.number} · {session.date} · {session.turns.length} turns</p>
    </header>
    {error && <p role="alert">{error}</p>}
    {!data && !error && <p role="status">Loading transcript…</p>}
    {data && session.turns.map(id => {
      const line = data[group.id][id].text;
      const split = line.indexOf(": ");
      const speaker = line.slice(0, split);
      return <article key={id} className={"archive-turn"+(speaker === group.speakers[0] ? " first-speaker" : "")}>
        <small>{speaker} · {id}</small><p>{line.slice(split+2)}</p>
        {session.captions[id] && <p className="source-caption">Image caption · {session.captions[id]}</p>}
      </article>;
    })}
    <footer>LoCoMo dataset · <a href="https://snap-research.github.io/locomo/">Maharana et al.</a></footer>
  </div>;
}
