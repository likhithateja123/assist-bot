import React, { useState } from "react";
import { Plus, Trash2, Copy } from "lucide-react";
import { api } from "../lib/api.js";

export default function PlatformsPage({ platforms, selectedPlatform, onRefresh, onSelect, notify }) {
  const [form, setForm] = useState({
    name: "",
    bot_name: "OmniAgent",
    welcome_message: "Hi! How can I help you today?",
    primary_color: "#2563EB",
    allowed_origins: "",
    system_persona: "You are a helpful, accurate, and concise assistant for this platform.",
    fallback_message:
      "I don't have enough verified information from this platform to answer that. Would you like to contact support?",
    similarity_threshold: 0.35,
  });
  const [saving, setSaving] = useState(false);

  const handleCreate = async (e) => {
    e.preventDefault();
    setSaving(true);
    try {
      const created = await api.createPlatform({
        ...form,
        allowed_origins: form.allowed_origins
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        similarity_threshold: Number(form.similarity_threshold),
      });
      notify(`Created platform "${created.name}".`);
      setForm({ ...form, name: "", allowed_origins: "" });
      await onRefresh(created.id);
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (id, name) => {
    if (!window.confirm(`Delete platform "${name}" and all its indexed vectors?`)) return;
    try {
      await api.deletePlatform(id);
      notify(`Deleted "${name}".`);
      await onRefresh();
    } catch (err) {
      notify(err.message, "error");
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Platforms &amp; Embed</h1>
        <p className="mt-0.5 text-sm text-slate-500">Manage multi-tenant workspaces, CORS origin allowlists, branding, and embed keys.</p>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <form onSubmit={handleCreate} className="card space-y-4 p-6">
          <h2 className="text-sm font-semibold text-slate-900">Create New Platform</h2>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">Platform Name</label>
              <input
                className="input"
                required
                placeholder="Acme Docs"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">Bot Name</label>
              <input
                className="input"
                required
                value={form.bot_name}
                onChange={(e) => setForm({ ...form, bot_name: e.target.value })}
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">Primary Accent Color</label>
              <div className="flex items-center gap-2">
                <input
                  type="color"
                  className="h-9 w-12 cursor-pointer rounded border border-slate-300"
                  value={form.primary_color}
                  onChange={(e) => setForm({ ...form, primary_color: e.target.value })}
                />
                <input
                  className="input"
                  value={form.primary_color}
                  onChange={(e) => setForm({ ...form, primary_color: e.target.value })}
                />
              </div>
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">Confidence Threshold (0-1)</label>
              <input
                type="number"
                step="0.05"
                min="0"
                max="1"
                className="input"
                value={form.similarity_threshold}
                onChange={(e) => setForm({ ...form, similarity_threshold: e.target.value })}
              />
            </div>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-600">Allowed Origins (comma-separated)</label>
            <input
              className="input"
              placeholder="https://docs.acme.com, https://*.acme.com"
              value={form.allowed_origins}
              onChange={(e) => setForm({ ...form, allowed_origins: e.target.value })}
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-600">Welcome Message</label>
            <input
              className="input"
              value={form.welcome_message}
              onChange={(e) => setForm({ ...form, welcome_message: e.target.value })}
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-600">System Persona</label>
            <textarea
              rows={2}
              className="input"
              value={form.system_persona}
              onChange={(e) => setForm({ ...form, system_persona: e.target.value })}
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-600">Fallback Refusal Message</label>
            <textarea
              rows={2}
              className="input"
              value={form.fallback_message}
              onChange={(e) => setForm({ ...form, fallback_message: e.target.value })}
            />
          </div>

          <button type="submit" disabled={saving} className="btn-primary w-full">
            <Plus className="h-4 w-4" /> {saving ? "Creating..." : "Create Platform"}
          </button>
        </form>

        <div className="space-y-4">
          <div className="card p-6">
            <h2 className="mb-3 text-sm font-semibold text-slate-900">Your Platforms ({platforms.length})</h2>
            <div className="space-y-2.5">
              {platforms.length === 0 && (
                <p className="text-xs text-slate-500">No platforms created yet.</p>
              )}
              {platforms.map((p) => (
                <div
                  key={p.id}
                  onClick={() => onSelect(p.id)}
                  className={`flex cursor-pointer items-center justify-between rounded-lg border p-3 transition ${
                    selectedPlatform?.id === p.id
                      ? "border-blue-500 bg-blue-50/40"
                      : "border-slate-200 hover:bg-slate-50"
                  }`}
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <span className="h-3.5 w-3.5 shrink-0 rounded-full" style={{ background: p.primary_color }} />
                    <div className="min-w-0">
                      <div className="truncate text-sm font-medium text-slate-900">{p.name}</div>
                      <div className="truncate text-xs text-slate-500">{p.widget_key}</div>
                    </div>
                  </div>
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        navigator.clipboard.writeText(p.embed_snippet || "");
                        notify("Copied embed script.");
                      }}
                      className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-200/70"
                      title="Copy embed snippet"
                    >
                      <Copy className="h-4 w-4" />
                    </button>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        handleDelete(p.id, p.name);
                      }}
                      className="rounded-lg p-1.5 text-red-500 hover:bg-red-50"
                      title="Delete platform"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>

          {selectedPlatform && (
            <div className="card p-6">
              <h3 className="text-sm font-semibold text-slate-900">Widget Preview ({selectedPlatform.bot_name})</h3>
              <div className="mt-3 overflow-hidden rounded-xl border border-slate-200 shadow-sm">
                <div
                  className="flex items-center gap-2.5 px-4 py-3 text-white"
                  style={{ background: selectedPlatform.primary_color }}
                >
                  <div className="flex h-7 w-7 items-center justify-center rounded-full bg-white/25 text-xs font-bold">
                    {selectedPlatform.bot_name.charAt(0).toUpperCase()}
                  </div>
                  <div>
                    <div className="text-sm font-semibold leading-none">{selectedPlatform.bot_name}</div>
                    <div className="mt-0.5 text-[10px] opacity-85">Grounded AI Assistant</div>
                  </div>
                </div>
                <div className="bg-slate-50 p-4">
                  <div className="inline-block max-w-[85%] rounded-xl rounded-bl-sm border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800">
                    {selectedPlatform.welcome_message}
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
