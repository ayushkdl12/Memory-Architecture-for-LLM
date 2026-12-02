"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

const links = [["/", "Chat", "◌"], ["/dashboard", "Memory", "▦"], ["/documents", "Documents", "▤"], ["/evaluation", "Evaluation", "≡"]];

export default function WorkspaceNav({ children, onNew }) {
  const pathname = usePathname();
  const [expanded, setExpanded] = useState(false);
  return <aside className="sidebar workspace-rail" onKeyDown={e => {
    if (e.key === "Escape") { setExpanded(false); e.currentTarget.querySelector(".rail-toggle")?.focus(); }
  }}>
    <div className="brand"><span className="memory-mark" aria-hidden="true">≋</span>Memory Agent
      <button className="rail-toggle" aria-expanded={expanded} aria-controls="workspace-navigation"
        onClick={() => setExpanded(!expanded)}>{expanded ? "Close" : "Menu"}</button>
    </div>
    <div id="workspace-navigation" className={"rail-content" + (expanded ? " expanded" : "")}>
      {onNew && <button className="new-chat" onClick={() => {onNew(); setExpanded(false);}}>＋ New chat</button>}
      <nav className="nav" aria-label="Workspace">{links.map(([href, name, symbol]) =>
        <Link key={href} href={href} aria-current={pathname === href ? "page" : undefined}
          className={pathname === href ? "active" : ""} onClick={() => setExpanded(false)}>
          <span aria-hidden="true">{symbol}</span>{name}
        </Link>)}</nav>
      {children && <div className="rail-history" onClick={e => {if (e.target.closest("button")) setExpanded(false);}}>{children}</div>}
    </div>
  </aside>;
}
