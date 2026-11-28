"use client";

import { useEffect, useState } from "react";
import { ReactFlow, Controls, Background, MarkerType, Position } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { api } from "../lib/api";

const columns = [
  ["users"], ["user_settings", "chat_sessions"], ["messages", "documents"],
  ["search_logs", "memory_atoms", "retrieval_logs", "document_chunks"],
  ["fact_versions", "retention_logs"]
];

export default function SchemaView() {
  const [tables, setTables] = useState([]);
  const [selected, setSelected] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    api("/schema").then(data => {
      setTables(data);
      setSelected(data.find(t => t.name === "memory_atoms")?.name || data[0]?.name || "");
    }).catch(e => setError(e.message));
  }, []);
  if (error) return <p role="alert">{error}</p>;
  const table = tables.find(t => t.name === selected);
  if (!table) return <p>Loading schema…</p>;
  const nodes = tables.map((t, i) => {
    const col = columns.findIndex(group => group.includes(t.name));
    const row = col >= 0 ? columns[col].indexOf(t.name) : i;
    return { id: t.name, data: { label: t.name }, position: { x: Math.max(0, col) * 230, y: row * 92 },
      sourcePosition: Position.Right, targetPosition: Position.Left,
      style: { borderColor: t.name === selected ? "#215fc5" : "#8993a4" } };
  });
  const edges = tables.flatMap(t => t.columns.filter(c => c.references).map(c => ({
    id: t.name + "." + c.name, source: c.references.split(".")[0], target: t.name,
    markerEnd: { type: MarkerType.ArrowClosed },
    style: { opacity: t.name === selected || c.references.startsWith(selected + ".") ? 1 : 0.25 },
  })));
  return <section>
    <div style={{height: 360}} aria-label="Database relationships">
      <ReactFlow nodes={nodes} edges={edges} fitView nodesDraggable={false} nodesConnectable={false}
        onNodeClick={(_, node) => setSelected(node.id)}><Background /><Controls /></ReactFlow>
    </div>
    <label>Database table <select value={selected} onChange={e => setSelected(e.target.value)}>
      {tables.map(t => <option key={t.name}>{t.name}</option>)}
    </select></label>
    <table><thead><tr><th>Column</th><th>Type</th><th>Key</th><th>References</th></tr></thead>
      <tbody>{table.columns.map(c => <tr key={c.name}>
        <td>{c.name}</td><td>{c.type}{c.nullable ? "" : " · required"}</td>
        <td>{c.primary ? "Primary" : c.references ? "Foreign" : ""}</td>
        <td>{c.references && <button onClick={() => setSelected(c.references.split(".")[0])}>{c.references}</button>}</td>
      </tr>)}</tbody>
    </table>
  </section>;
}
