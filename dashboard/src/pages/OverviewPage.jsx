import React, { useEffect, useState } from "react";
import { Copy, Check, Database, MessageSquare, Sparkles, ThumbsUp } from "lucide-react";
import { api } from "../lib/api.js";

export default function OverviewPage({ platform, onNavigate, notify }) {
  const [stats, setStats] = useState(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!platform) return;
    api.getAnalytics(platform.id).then(setStats).catch(() => setStats(null));
  }, [platform]);

  if (!platform) {
    return (
      <div className="card p-10 text-center">
        <h2 className="text-lg font-semibold text-slate-900">Welcome to OmniAgent</h2>
        <p className="mt-1 text-sm text-slate-500">Create your first platform workspace to get an embeddable AI agent widget.</p>
        <button onClick={() => onNavigate("platforms")} className="btn-primary mt-5">
          Create First Platform
        </button>
      </div>
    );
  }

  const copySnippet = () => {
    navigator.clipboard.writeText(platform.embed_snippet || "");
    setCopied(true);
    notify("Embed snippet copied to clipboard.");
    setTimeout(() => setCopied(false), 1800);
  };

  const kpis = [
    { label: "Conversations", value: stats?.total_conversations ?? "—", icon: MessageSquare, color: "text-blue-600 bg-blue-50" },
    { label: "Indexed Chunks", value: stats?.total_documents ?? "—", icon: Database, color: "text-indigo-600 bg-indigo-50" },
    { label: "Open Knowledge Gaps", value: stats?.open_knowledge_gaps ?? "—", icon: Sparkles, color: "text-amber-600 bg-amber-50" },
    {
      label: "Positive Feedback",
      value: stats?.positive_feedback ?? "—",
      icon: ThumbsUp,
      color: "text-emerald-600 bg-emerald-50",
    },
  ];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">{platform.name}</h1>
        <p className="mt-0.5 text-sm text-slate-500">
          Widget key <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-700">{platform.widget_key}</code>
          {stats && <> · Fallback rate: {(stats.fallback_rate * 100).toFixed(1)}%</>}
        </p>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {kpis.map((k) => {
          const Icon = k.icon;
          return (
            <div key={k.label} className="card p-5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-slate-500">{k.label}</span>
                <div className={`rounded-lg p-2 ${k.color}`}>
                  <Icon className="h-4 w-4" />
                </div>
              </div>
              <div className="mt-2 text-2xl font-semibold text-slate-900">{k.value}</div>
            </div>
          );
        })}
      </div>

      <div className="card p-6">
        <div className="flex items-center justify-between gap-4">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">Universal Embed Snippet</h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Paste this single script tag before <code>&lt;/body&gt;</code> on any website or web app. Uses Shadow DOM for zero CSS conflicts.
            </p>
          </div>
          <button onClick={copySnippet} className="btn-secondary shrink-0 text-xs">
            {copied ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}
            {copied ? "Copied" : "Copy Script"}
          </button>
        </div>
        <pre className="mt-3 overflow-x-auto rounded-lg bg-slate-900 p-4 text-xs leading-relaxed text-slate-100">
          {platform.embed_snippet}
        </pre>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <button onClick={() => onNavigate("providers")} className="card p-5 text-left transition hover:border-blue-300">
          <div className="text-sm font-semibold text-slate-900">1. Configure BYOK Keys</div>
          <p className="mt-1 text-xs text-slate-500">Add Gemini, OpenRouter, OpenAI, or Anthropic keys encrypted with Fernet.</p>
        </button>
        <button onClick={() => onNavigate("knowledge")} className="card p-5 text-left transition hover:border-blue-300">
          <div className="text-sm font-semibold text-slate-900">2. Ingest Knowledge</div>
          <p className="mt-1 text-xs text-slate-500">Crawl websites, upload PDF/DOCX/CSV files, or author Golden Q&amp;A pairs.</p>
        </button>
        <button onClick={() => onNavigate("learning")} className="card p-5 text-left transition hover:border-blue-300">
          <div className="text-sm font-semibold text-slate-900">3. Close Knowledge Gaps</div>
          <p className="mt-1 text-xs text-slate-500">Review low-confidence queries &amp; promote approved answers to Golden Q&amp;A.</p>
        </button>
      </div>
    </div>
  );
}
