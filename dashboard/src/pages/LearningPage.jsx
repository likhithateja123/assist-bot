import React, { useEffect, useState } from "react";
import { Sparkles, Check, X } from "lucide-react";
import { api } from "../lib/api.js";

export default function LearningPage({ platform, notify }) {
  const [gaps, setGaps] = useState([]);
  const [drafts, setDrafts] = useState({});
  const [busyId, setBusyId] = useState(null);

  const load = () => {
    if (!platform) return;
    api.listGaps(platform.id).then(setGaps).catch((e) => notify(e.message, "error"));
  };

  useEffect(load, [platform]);

  const handleSuggest = async (gap) => {
    setBusyId(gap.id);
    try {
      const res = await api.suggestGap(platform.id, gap.id);
      setDrafts((d) => ({ ...d, [gap.id]: res.suggested_answer }));
      notify("AI draft generated. Review and edit before promoting.");
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusyId(null);
    }
  };

  const handlePromote = async (gap) => {
    const answer = (drafts[gap.id] ?? gap.suggested_answer ?? "").trim();
    if (!answer) {
      notify("Write or generate an answer before promoting.", "error");
      return;
    }
    setBusyId(gap.id);
    try {
      await api.promoteGap(platform.id, gap.id, { answer, priority: 30 });
      notify("Promoted to Golden Q&A and indexed into pgvector!");
      load();
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusyId(null);
    }
  };

  const handleDismiss = async (gap) => {
    try {
      await api.dismissGap(platform.id, gap.id);
      notify("Gap dismissed.");
      load();
    } catch (err) {
      notify(err.message, "error");
    }
  };

  if (!platform) return <div className="card p-8 text-sm text-slate-500">Select or create a platform first.</div>;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Self-Learning Knowledge Gap Queue</h1>
        <p className="mt-0.5 text-sm text-slate-500">
          Human-in-the-loop continuous learning: approve flagged queries and promote them straight to high-priority Golden Q&amp;A vectors.
        </p>
      </div>

      {gaps.length === 0 ? (
        <div className="card p-10 text-center text-sm text-slate-500">
          No knowledge gaps logged yet. Unanswered queries, low-confidence refusals, and thumbs-down feedback appear here automatically.
        </div>
      ) : (
        <div className="space-y-4">
          {gaps.map((g) => (
            <div key={g.id} className="card p-5">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2">
                    <span
                      className={`badge ${
                        g.status === "open"
                          ? "bg-amber-50 text-amber-700"
                          : g.status === "promoted"
                          ? "bg-emerald-50 text-emerald-700"
                          : "bg-slate-100 text-slate-600"
                      }`}
                    >
                      {g.status}
                    </span>
                    <span className="badge bg-slate-100 text-slate-600">{g.reason}</span>
                    {g.top_score != null && (
                      <span className="text-xs text-slate-400">top score: {Number(g.top_score).toFixed(3)}</span>
                    )}
                  </div>
                  <div className="mt-2 text-sm font-medium text-slate-900">{g.query_text}</div>
                </div>
              </div>

              {g.status === "open" ? (
                <div className="mt-4 space-y-3">
                  <textarea
                    rows={3}
                    className="input"
                    placeholder="Write the authoritative verified answer or click AI Suggest..."
                    value={drafts[g.id] ?? g.suggested_answer ?? ""}
                    onChange={(e) => setDrafts((d) => ({ ...d, [g.id]: e.target.value }))}
                  />
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      onClick={() => handleSuggest(g)}
                      disabled={busyId === g.id}
                      className="btn-secondary text-xs"
                    >
                      <Sparkles className="h-3.5 w-3.5" /> AI Suggest Draft
                    </button>
                    <button
                      onClick={() => handlePromote(g)}
                      disabled={busyId === g.id}
                      className="btn-primary text-xs"
                    >
                      <Check className="h-3.5 w-3.5" /> Promote to Knowledge Base
                    </button>
                    <button onClick={() => handleDismiss(g)} className="btn-secondary text-xs text-slate-500">
                      <X className="h-3.5 w-3.5" /> Dismiss
                    </button>
                  </div>
                </div>
              ) : (
                g.final_answer && (
                  <p className="mt-3 rounded-lg bg-slate-50 p-3 text-xs text-slate-700">{g.final_answer}</p>
                )
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
