import React from "react";
import {
  Activity,
  Bot,
  Database,
  Globe,
  KeyRound,
  MessageSquare,
  Sparkles,
} from "lucide-react";

const NAV_ITEMS = [
  { id: "overview", label: "Overview", icon: Activity },
  { id: "platforms", label: "Platforms & Embed", icon: Globe },
  { id: "providers", label: "BYOK Providers", icon: KeyRound },
  { id: "knowledge", label: "Knowledge Base", icon: Database },
  { id: "learning", label: "Self-Learning", icon: Sparkles },
  { id: "playground", label: "Playground", icon: MessageSquare },
];

export default function Sidebar({ activePage, onNavigate, platforms, selectedId, onSelectPlatform }) {
  return (
    <aside className="flex w-64 shrink-0 flex-col border-r border-slate-200 bg-white">
      <div className="flex items-center gap-2.5 border-b border-slate-200 px-5 py-4">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-600 text-white">
          <Bot className="h-5 w-5" />
        </div>
        <div>
          <div className="text-sm font-semibold tracking-tight text-slate-900">OmniAgent</div>
          <div className="text-[11px] text-slate-500">Multi-Tenant AI Platform</div>
        </div>
      </div>

      <div className="border-b border-slate-100 p-4">
        <label className="mb-1.5 block text-[11px] font-medium uppercase tracking-wider text-slate-500">
          Active Platform
        </label>
        <select
          className="input py-1.5 text-xs font-medium"
          value={selectedId || ""}
          onChange={(e) => onSelectPlatform(e.target.value)}
        >
          {platforms.length === 0 && <option value="">No platforms yet</option>}
          {platforms.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </div>

      <nav className="flex-1 space-y-1 p-3">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active = activePage === item.id;
          return (
            <button
              key={item.id}
              onClick={() => onNavigate(item.id)}
              className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition ${
                active
                  ? "bg-blue-50 text-blue-700"
                  : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"
              }`}
            >
              <Icon className="h-4 w-4" />
              <span>{item.label}</span>
            </button>
          );
        })}
      </nav>

      <div className="border-t border-slate-200 px-5 py-3 text-[11px] text-slate-400">
        Hybrid RAG · pgvector HNSW · BYOK
      </div>
    </aside>
  );
}
