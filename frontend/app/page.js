"use client";

import MatchedComparison from "./MatchedComparison";
import MemoryInspector, {ModePicker, modes} from "./MemoryInspector";
import {HistoryGroups, Transcript} from "./LoCoMoHistory";
import { downloadText } from "./lib/download";
import WorkspaceNav from "./WorkspaceNav";
import MemoryPrint from "./MemoryPrint";

import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import hljs from "highlight.js";
import "highlight.js/styles/github-dark.css";
import {
  api,
  listSessions,
  createSession,
  getSession,
  deleteSession,
  streamChat,
  getSettings,
  updateSettings,
} from "./lib/api";

const PRESETS = [
  { name: "Concise", text: "Be concise. Prefer short answers over long ones." },
  { name: "Friendly", text: "Be warm, friendly and encouraging in your tone." },
  { name: "Academic", text: "Answer academically: precise, formal, and cite sources when possible." },
  { name: "Tutor", text: "Act as a patient tutor: explain step by step and check understanding." },
  { name: "Professional", text: "Use professional, business-appropriate language." },
];

const ARTIFACT_LANGS = new Set(["html", "svg", "python", "javascript", "js", "ts", "sql", "json", "bash", "css"]);

function fmtDate(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString("en-CA"); // YYYY-MM-DD in local tz
}

function speak(text) {
  if (!("speechSynthesis" in window)) return;
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  window.speechSynthesis.speak(u);
}

function CodeBlock({ className, children, onArtifact }) {
  const match = /language-(\w+)/.exec(className || "");
  const lang = match ? match[1].toLowerCase() : "text";
  const code = String(children).replace(/\n$/, "");
  let highlighted = null;
  try {
    highlighted = hljs.highlight(code, { language: lang }).value;
  } catch {}
  return (
    <div className="code-block">
      <div className="code-head">
        <span className="code-lang">{lang}</span>
        <span className="code-actions">
          <button onClick={() => navigator.clipboard?.writeText(code)}>Copy</button>
          {ARTIFACT_LANGS.has(lang) && (
            <button onClick={() => onArtifact(code, lang)}>⧉ Open</button>
          )}
        </span>
      </div>
      <pre>
        {highlighted ? (
          <code dangerouslySetInnerHTML={{ __html: highlighted }} />
        ) : (
          <code>{code}</code>
        )}
      </pre>
    </div>
  );
}

function Markdown({ text, onArtifact }) {
  return (
    <div className="md">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          code({ className, children, ...props }) {
            if (!className) return <code {...props}>{children}</code>;
            return <CodeBlock className={className} onArtifact={onArtifact}>{children}</CodeBlock>;
          },
          a({ href, children }) {
            return (
              <a href={href} target="_blank" rel="noreferrer">
                {children}
              </a>
            );
          },
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
}

function ArtifactPanel({ artifact, onClose }) {
  if (!artifact) return null;
  const { code, language } = artifact;
  let body;
  if (language === "html") {
    body = <iframe sandbox="" srcDoc={code} className="artifact-frame" title="artifact" />;
  } else if (language === "svg") {
    body = <iframe sandbox="" referrerPolicy="no-referrer" srcDoc={'<meta http-equiv="Content-Security-Policy" content="default-src &apos;none&apos;; style-src &apos;unsafe-inline&apos;">' + code} className="artifact-frame" title="SVG preview" />;
  } else {
    let highlighted = null;
    try {
      highlighted = hljs.highlight(code, { language }).value;
    } catch {}
    body = (
      <pre className="artifact-code">
        {highlighted ? (
          <code dangerouslySetInnerHTML={{ __html: highlighted }} />
        ) : (
          <code>{code}</code>
        )}
      </pre>
    );
  }
  return (
    <div className="artifact-overlay" onClick={onClose}>
      <div className="artifact-panel" onClick={(e) => e.stopPropagation()}>
        <div className="artifact-head">
          <span>⧉ {language}</span>
          <span className="code-actions">
            <button onClick={() => navigator.clipboard?.writeText(code)}>Copy</button>
            <button onClick={onClose}>✕</button>
          </span>
        </div>
        {body}
      </div>
    </div>
  );
}

function SettingsModal({ value, onClose, onSave, compact, setCompact }) {
  const [text, setText] = useState(value);
  const dialogRef = useRef(null);
  useEffect(() => {
    const dialog = dialogRef.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog ref={dialogRef} className="modal settings-dialog" aria-label="Chat settings" onCancel={onClose}>
        <div className="modal-head">
          <h3>Chat settings</h3>
          <label className="density-setting"><input type="checkbox" checked={compact} onChange={e=>setCompact(e.target.checked)}/>Compact message spacing</label>
          <h4>Custom instructions</h4>
          <p className="muted">
            Choose a response style or write your own instructions.
          </p>
        </div>
        <div className="presets">
          {PRESETS.map((p) => (
            <button key={p.name} className="btn ghost" onClick={() => setText(p.text)}>
              {p.name}
            </button>
          ))}
        </div>
        <textarea
          className="settings-input"
          rows={6}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="e.g. Always answer in bullet points. I am a backend engineer — use technical terms."
        />
        <div className="modal-actions">
          <button className="btn ghost" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" onClick={() => onSave(text)}>
            Save
          </button>
        </div>
    </dialog>
  );
}

function Nav({ sessions, currentId, onSelect, onNew, onDelete, search, setSearch, groups, archive, setArchive, archiveError }) {
  return (
    <WorkspaceNav onNew={onNew}>
      <input className="chat-search" aria-label="Search conversations" placeholder="Search conversations" value={search} onChange={e=>setSearch(e.target.value)} />
      <div className="sessions history-scroll">
        <h2 className="history-label">LoCoMo history</h2>
        {archiveError && <p role="alert">{archiveError}</p>}
        <HistoryGroups groups={groups} selected={archive} search={search} onSelect={setArchive}/>
        <h2 className="history-label">Your conversations</h2>
        {sessions.length === 0 && (
          <div className="muted" style={{ padding: 12, fontSize: 13 }}>
            No conversations yet.
          </div>
        )}
        {sessions.filter(s=>s.title.toLowerCase().includes(search.toLowerCase())).map((s) => (
          <div
            key={s.session_id}
            className={`session-item ${s.session_id === currentId ? "active" : ""}`}
          >
            <button className="session-select" title={s.title} onClick={() => onSelect(s.session_id)}>{s.title}</button>
            <button className="session-delete" aria-label={`Delete ${s.title}`} onClick={() => onDelete(s.session_id)}>×</button>
          </div>
        ))}
      </div>
    </WorkspaceNav>
  );
}

export default function ChatPage() {

  const [groups, setGroups] = useState([]);
  const [archive, setArchive] = useState(null);
  const [archiveError, setArchiveError] = useState("");
  useEffect(() => {
    fetch("/locomo-history.json").then(r => {
      if (!r.ok) throw Error("Could not load LoCoMo history.");
      return r.json();
    }).then(setGroups).catch(e => setArchiveError(e.message));
  }, []);
  const [railHidden,setRailHidden] = useState(false);
  const [compact,setCompact] = useState(false);
  useEffect(()=>{setCompact(localStorage.getItem("chat-compact")==="true");},[]);
  function changeDensity(value) {
    setCompact(value);
    localStorage.setItem("chat-compact", String(value));
  }
  const [mode, setMode] = useState("architecture");
  const [inspect, setInspect] = useState(false);
  const [view, setView] = useState(null);
  const [sessionSearch, setSessionSearch] = useState("");
  const [sessions, setSessions] = useState([]);
  const selection = useRef(0);
  const [loadingChat, setLoadingChat] = useState(false);
  const [currentId, setCurrentId] = useState(null);
  const [finding, setFinding] = useState(false);
  const [term, setTerm] = useState("");
  const [cursor, setCursor] = useState(0);
  const [messages, setMessages] = useState([]);
  const matches = term.trim() ? messages.flatMap((m,i) =>
    m.content?.toLowerCase().includes(term.trim().toLowerCase()) ? [i] : []) : [];
  const match = finding ? matches[cursor % matches.length] : undefined;
  const transcript = useRef(null);
  useEffect(() => {
    setTerm(""); setCursor(0); setFinding(false);
  }, [currentId, archive]);
  useEffect(() => {
    if (match != null) transcript.current?.children[match]?.scrollIntoView({block:"center"});
  }, [match, term]);
  const [input, setInput] = useState("");
  const [expiresAt, setExpiresAt] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState(null);
  const [showSettings, setShowSettings] = useState(false);
  const [instructions, setInstructions] = useState("");
  const [artifact, setArtifact] = useState(null);
  const bottomRef = useRef(null);
  const historyRef = useRef([]);
  const inputRef = useRef(null);
  const expiryRef = useRef(null);
  const searchedRef = useRef(0);

  useEffect(() => {
    listSessions()
      .then((ss) => {
        setSessions(ss);
        if (ss.length && !selection.current) selectSession(ss[0].session_id);
      })
      .catch((e) => setError(e.message));
    getSettings().then((s) => setInstructions(s.custom_instructions)).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!inspect) return;
    let cancelled = false;
    setView(null);
    if (currentId) {
      api(`/sessions/${currentId}/memory-view?mode=${mode}`)
        .then(data => { if (!cancelled) setView(data); })
        .catch(e => { if (!cancelled) setView({error:e.message}); });
    } else setView({stored:[], candidates:[], query:null, context:null});
    return () => { cancelled = true; };
  }, [inspect, currentId, mode, streaming]);
  useEffect(() => {
    const close = e => { if (e.key === "Escape") { setShowSettings(false); setInspect(false); } };
    window.addEventListener("keydown",close);
    return () => window.removeEventListener("keydown",close);
  }, []);
  const scrollBottom = () =>
    bottomRef.current?.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });

  async function selectSession(id) {
    if (streaming) return;
    const request = ++selection.current;
    setLoadingChat(true);
    try {
      const data = await getSession(id);
      if (request !== selection.current) return;
      setCurrentId(id);
      setMessages(data.messages);
      setError(null);
      historyRef.current = data.messages.map(({role, content}) => ({role, content}));
      scrollBottom();
    } catch (e) {
      if (request === selection.current) setError(e.message);
    } finally {
      if (request === selection.current) setLoadingChat(false);
    }
  }

  async function newChat() {
    if (streaming || loadingChat) return;
    ++selection.current;
    setLoadingChat(true);
    let s;
    try {
      s = await createSession();
    } catch (e) {
      setError(e.message);
      return;
    } finally {
      setLoadingChat(false);
    }
    setSessions((prev) => [s, ...prev]);
    setCurrentId(s.session_id);
    setMessages([]);
    historyRef.current = [];
    setError(null);
  }

  async function handleDelete(id) {
    if (streaming || loadingChat) return;
    await deleteSession(id);
    const rest = sessions.filter((s) => s.session_id !== id);
    setSessions(rest);
    if (currentId === id) {
      setCurrentId(null);
      setMessages([]);
      historyRef.current = [];
      if (rest.length) selectSession(rest[0].session_id);
    }
  }

  async function send() {
    const raw = input.trim();
    if (!raw || streaming || loadingChat) return;
    ++selection.current;

    let text = raw;

    setInput("");
    setError(null);
    setStreaming(true);
    searchedRef.current = 0;

    const localHistory = historyRef.current;
    const userMsg = {
      role: "user",
      content: raw,
    };
    const asstMsg = { role: "assistant", content: "", chips: [], searched: 0 };
    setMessages((prev) => [...prev, userMsg, asstMsg]);
    scrollBottom();

    let sessionId = currentId;
    let reply = "";
    const sentExpiry = expiresAt;
    setExpiresAt("");

    try {
      await streamChat(
        {
          sessionId,
          text,
          history: localHistory,
          expiresAt: mode === "architecture" ? sentExpiry || undefined : undefined,
          memoryMode: mode,
        },
        (evt) => {
          if (evt.type === "session" && evt.session_id) {
            sessionId = evt.session_id;
            if (!currentId) {
              setCurrentId(evt.session_id);
              setSessions((prev) => [
                { session_id: evt.session_id, title: raw.slice(0, 40) },
                ...prev,
              ]);
            }
          } else if (evt.type === "search") {
            searchedRef.current = evt.count || 0;
          } else if (evt.type === "delta") {
            reply += evt.delta;
            setMessages((prev) => {
              const next = [...prev];
              next[next.length - 1] = {
                ...asstMsg,
                content: reply,
                searched: searchedRef.current,
              };
              return next;
            });
            scrollBottom();
          } else if (evt.type === "done") {
            setMessages((prev) => {
              const next = [...prev];
              next[next.length - 1] = {
                ...asstMsg,
                content: reply,
                chips: evt.retrieved || [],
                searched: searchedRef.current,
              };
              return next;
            });
          } else if (evt.type === "error") {
            setError(evt.message);
          }
        }
      );
    } catch (e) {
      setError(e.message);
    }

    if (sessionId) historyRef.current = [...localHistory, userMsg, { role: "assistant", content: reply }];
    setStreaming(false);
    if (sessionId) listSessions().then(setSessions);
  }

  async function saveInstructions(text) {
    try {
      await updateSettings(text);
      setInstructions(text);
      setShowSettings(false);
    } catch (e) {
      setError(e.message);
    }
  }

  return (
    <div className={"app chat-workspace"+(compact ? " compact-chat" : "")+(railHidden ? " rail-hidden" : "")}>
      <Nav
        search={sessionSearch} setSearch={setSessionSearch}
        sessions={sessions}
        currentId={archive ? null : currentId}
        groups={groups} archive={archive} setArchive={setArchive} archiveError={archiveError}
        onSelect={id => {setArchive(null); selectSession(id);}}
        onNew={() => {setArchive(null); newChat();}}
        onDelete={handleDelete}
      />
      <main className={"main" + (!archive && !messages.length && !inspect ? " fresh-chat" : "")}>
        <div className="chat-header">
          <button className="sidebar-toggle" aria-label={railHidden ? "Open sidebar" : "Close sidebar"} aria-expanded={!railHidden} onClick={()=>setRailHidden(!railHidden)}>☰</button>
          <span className="chat-title">{archive ? "LoCoMo · " + archive.group.id + " · Session " + archive.session.number : sessions.find(s => s.session_id === currentId)?.title || "New conversation"}</span>
          {!archive && <span className="header-actions">
            <button className="header-btn" aria-expanded={inspect} onClick={()=>setInspect(!inspect)}>
              {modes.find(([id])=>id===mode)[1]} ▾
            </button>
            {!!messages.length && <button className="header-btn" disabled={loadingChat || streaming} onClick={() => {
              const title = sessions.find(s => s.session_id === currentId)?.title || "Chat";
              downloadText(title, [title,...messages.map(m => (m.role === "user" ? "You" : "Assistant")+"\n"+m.content)].join("\n\n"));
            }}>Export</button>}
            {!!messages.length && <button className="header-btn" aria-expanded={finding}
              onClick={() => setFinding(!finding)}>Find</button>}
            <button className="header-btn" onClick={() => setShowSettings(true)}>Settings</button>
          </span>}
        </div>

        {archive ? <Transcript key={archive.group.id+"-"+archive.session.number} {...archive}/> : <>
        {inspect && <section className="chat-inspector" aria-label="Chat memory settings">
          <ModePicker mode={mode} onChange={setMode} disabled={streaming}/>
          <p className="inspector-note">Applies to your next message. Stored items are scoped to this chat. Retrieval shows the latest recorded request in this mode.</p>
          {view?.error ? <p role="alert">{view.error}</p> : view ? <MemoryInspector mode={mode} {...view}/> : <p>Loading memory…</p>}
          {currentId && <MatchedComparison key={currentId} sessionId={currentId}/>}
        </section>}
        {loadingChat && <div className="find-strip" role="status">Loading conversation…</div>}
        {finding && <div className="find-strip" role="search" onKeyDown={e => {
          if (e.key === "Escape") { e.stopPropagation(); setFinding(false); }
          if (e.key === "Enter" && e.target.tagName === "INPUT" && matches.length)
            setCursor((cursor + (e.shiftKey ? -1 : 1) + matches.length) % matches.length);
        }}>
          <input type="search" autoFocus aria-label="Find in conversation" placeholder="Find in conversation"
            value={term} onChange={e => { setTerm(e.target.value); setCursor(0); }}/>
          <span aria-live="polite">{matches.length ? (cursor % matches.length + 1)+" / "+matches.length : term.trim() ? "No matches" : ""}</span>
          <button aria-label="Previous match" disabled={!matches.length} onClick={()=>setCursor((cursor+matches.length-1)%matches.length)}>↑</button>
          <button aria-label="Next match" disabled={!matches.length} onClick={()=>setCursor((cursor+1)%matches.length)}>↓</button>
          <button onClick={()=>setFinding(false)}>Close</button>
        </div>}
        <div className="messages" ref={transcript}>
          {messages.length === 0 && (
            <div className="empty">
              <MemoryPrint />
              <h1>What’s on your mind?</h1>
              <p>Start with a question, or tell me something to remember.</p>

            </div>
          )}
          {messages.map((m, i) => (
            <div key={i} className={`msg-row ${m.role}`} data-match={match === i}>
              <div className={`avatar ${m.role}`}>
                {m.role === "user" ? "U" : "AI"}
              </div>
              <div className="bubble">
                {m.searched > 0 && (
                  <div className="chips">
                    <span className="chip chip-search">🔎 searched the web ({m.searched} sources)</span>
                  </div>
                )}
                {m.chips?.length > 0 && (
                  <div className="chips">
                    {m.chips.map((c, ci) => (
                      <span key={ci} className="chip chip-memory">
                        🧠 {c.subject}/{c.attribute}
                        {c.expires_at ? ` · ⏳ until ${fmtDate(c.expires_at)}` : ""}
                      </span>
                    ))}
                  </div>
                )}
                <div className="msg-text">
                  {m.role === "assistant" && m.content ? (
                    <Markdown text={m.content} onArtifact={(code, lang) => setArtifact({ code, language: lang })} />
                  ) : (
                    (m.content || (streaming && "…"))
                  )}
                </div>
                {m.role === "assistant" && m.content && (
                  <div className="reply-actions"><button title="Copy response" onClick={()=>navigator.clipboard?.writeText(m.content)}>Copy</button>
                  <button className="speak-btn" title="Read aloud" onClick={() => speak(m.content)}>
                    Read aloud
                  </button></div>
                )}
              </div>
            </div>
          ))}
          {error && <div style={{ color: "var(--danger)", textAlign: "center", padding: 8 }}>⚠ {error}</div>}
          <div ref={bottomRef} />
        </div>

        <div className="composer">
          {expiresAt && (
            <div className="expiry-chip-row">
              <button className="chip chip-expiry" onClick={() => setExpiresAt("")} title="Remove expiry">
                ⏳ remembers until {expiresAt} ✕
              </button>
            </div>
          )}
          <div className="composer-row">
            <input
              ref={expiryRef}
              type="date"
              style={{ display: "none" }}
              onChange={(e) => {
                setExpiresAt(e.target.value);
                e.target.value = "";
              }}
            />
            <button
              className={`icon-btn ${expiresAt ? "expiry-on" : ""}`}
              onClick={() => expiryRef.current?.showPicker?.() || expiryRef.current?.click()}
              title="Choose an expiry for an architecture memory"
              disabled={streaming || mode !== "architecture"}
            >
              ◷
            </button>
            <textarea
              ref={inputRef} aria-label="Message"
              rows={1}
              value={input}
              placeholder="Ask anything…"
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  send();
                }
              }}
            />
            <button aria-label="Send message" onClick={send} disabled={loadingChat || streaming || !input.trim()}>
              {streaming ? "…" : "↑"}
            </button>
          </div>
          {!messages.length && (<div className="prompt-options">{[
                ["Recall a memory", "What do you remember about me?"],
                ["Set a goal", "My next goal is "],
                ["Save a preference", "I prefer "]
              ].map(([label, draft]) => <button key={label} onClick={() => {setInput(draft); inputRef.current?.focus();}}>{label}</button>)}</div>)}
        </div>
        </>}
      </main>

      {showSettings && (
        <SettingsModal
          compact={compact} setCompact={changeDensity}
          value={instructions}
          onClose={() => setShowSettings(false)}
          onSave={saveInstructions}
        />
      )}
      {artifact && <ArtifactPanel artifact={artifact} onClose={() => setArtifact(null)} />}
    </div>
  );
}
