"use client";

export default function KnowledgeGraphView() {
  return (
    <div style={{ height: "calc(100vh - 220px)", minHeight: 480 }}>
      <iframe
        src="/knowledge-graph/index.html"
        title="Knowledge Graph Explorer"
        style={{
          width: "100%",
          height: "100%",
          border: "1px solid #e4e8f0",
          borderRadius: 12,
          background: "#ffffff",
          boxShadow: "0 1px 3px rgba(16,24,40,.06)",
        }}
      />
    </div>
  );
}
