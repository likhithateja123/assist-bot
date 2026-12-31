import React, { useEffect, useState } from "react";
import { KeyRound, ShieldCheck, Trash2 } from "lucide-react";
import { api } from "../lib/api.js";

const PROVIDER_DEFAULTS = {
  gemini: { model: "gemini-2.5-flash", embed: "text-embedding-004", baseUrl: "" },
  openrouter: { model: "google/gemini-2.0-flash-001", embed: "openai/text-embedding-3-small", baseUrl: "https://openrouter.ai/api/v1" },
  openai: { model: "gpt-4o-mini", embed: "text-embedding-3-small", baseUrl: "https://api.openai.com/v1" },
  anthropic: { model: "claude-3-5-haiku-latest", embed: "", baseUrl: "https://api.anthropic.com/v1" },
  openai_compatible: { model: "gpt-4o-mini", embed: "text-embedding-3-small", baseUrl: "" },
};

export default function ProvidersPage({ platform, notify }) {
  const [providers, setProviders] = useState([]);
  const [form, setForm] = useState({
    provider: "gemini",
    api_key: "",
    base_url: "",
    default_model: "gemini-2.5-flash",
    embedding_model: "text-embedding-004",
    is_primary: true,
    is_fallback: false,
  });
  const [saving, setSaving] = useState(false);

  const load = () => {
    if (!platform) return;
    api.listProviders(platform.id).then(setProviders).catch((e) => notify(e.message, "error"));
  };

  useEffect(load, [platform]);

  const handleProviderChange = (provider) => {
    const d = PROVIDER_DEFAULTS[provider] || {};
    setForm({
      ...form,
      provider,
      default_model: d.model || "",
      embedding_model: d.embed || "",
      base_url: d.baseUrl || "",
    });
  };

  const handleSave = async (e) => {
    e.preventDefault();
    if (!platform) return;
    setSaving(true);
    try {
      await api.upsertProvider(platform.id, {
        ...form,
        api_key: form.api_key || undefined,
        base_url: form.base_url || undefined,
        default_model: form.default_model || undefined,
        embedding_model: form.embedding_model || undefined,
      });
      notify(`Saved ${form.provider} configuration (encrypted with Fernet).`);
      setForm({ ...form, api_key: "" });
      load();
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (prov) => {
    try {
      await api.deleteProvider(platform.id, prov);
      notify(`Removed ${prov}.`);
      load();
    } catch (err) {
      notify(err.message, "error");
    }
  };

  if (!platform) return <div className="card p-8 text-sm text-slate-500">Select or create a platform first.</div>;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">BYOK LLM Providers</h1>
        <p className="mt-0.5 text-sm text-slate-500">
          API keys are encrypted at rest with Fernet symmetric encryption before storing in Supabase. Automatic 429 fallback switches from primary to secondary provider.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <form onSubmit={handleSave} className="card space-y-4 p-6">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            <KeyRound className="h-4 w-4 text-blue-600" />
            Configure Provider Key
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-600">Provider</label>
            <select
              className="input"
              value={form.provider}
              onChange={(e) => handleProviderChange(e.target.value)}
            >
              <option value="gemini">Google Gemini</option>
              <option value="openrouter">OpenRouter</option>
              <option value="openai">OpenAI</option>
              <option value="anthropic">Anthropic</option>
              <option value="openai_compatible">Custom OpenAI-Compatible Endpoint</option>
            </select>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-600">API Key (leave blank to keep existing)</label>
            <input
              type="password"
              className="input"
              placeholder="AIza... / sk-or-... / sk-..."
              value={form.api_key}
              onChange={(e) => setForm({ ...form, api_key: e.target.value })}
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">Chat Model</label>
              <input
                className="input"
                value={form.default_model}
                onChange={(e) => setForm({ ...form, default_model: e.target.value })}
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">Embedding Model (768d)</label>
              <input
                className="input"
                placeholder="text-embedding-004"
                value={form.embedding_model}
                onChange={(e) => setForm({ ...form, embedding_model: e.target.value })}
              />
            </div>
          </div>

          {form.provider !== "gemini" && (
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">Base URL</label>
              <input
                className="input"
                placeholder="https://openrouter.ai/api/v1"
                value={form.base_url}
                onChange={(e) => setForm({ ...form, base_url: e.target.value })}
              />
            </div>
          )}

          <div className="flex items-center gap-5 pt-1 text-xs text-slate-700">
            <label className="flex cursor-pointer items-center gap-2">
              <input
                type="checkbox"
                checked={form.is_primary}
                onChange={(e) => setForm({ ...form, is_primary: e.target.checked })}
              />
              Primary provider
            </label>
            <label className="flex cursor-pointer items-center gap-2">
              <input
                type="checkbox"
                checked={form.is_fallback}
                onChange={(e) => setForm({ ...form, is_fallback: e.target.checked })}
              />
              Fallback on HTTP 429
            </label>
          </div>

          <button type="submit" disabled={saving} className="btn-primary w-full">
            <ShieldCheck className="h-4 w-4" /> {saving ? "Encrypting & Saving..." : "Save Encrypted Key"}
          </button>
        </form>

        <div className="card p-6">
          <h2 className="mb-3 text-sm font-semibold text-slate-900">Active Keys ({providers.length})</h2>
          <div className="space-y-3">
            {providers.length === 0 && (
              <p className="text-xs text-slate-500">No tenant BYOK keys configured yet. Backend env defaults will be used if set.</p>
            )}
            {providers.map((p) => (
              <div key={p.id} className="flex items-center justify-between rounded-lg border border-slate-200 p-3.5">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-semibold capitalize text-slate-900">{p.provider.replace("_", " ")}</span>
                    {p.is_primary && <span className="badge bg-blue-50 text-blue-700">Primary</span>}
                    {p.is_fallback && <span className="badge bg-amber-50 text-amber-700">Fallback</span>}
                  </div>
                  <div className="mt-1 text-xs text-slate-500">
                    Key: <code>{p.key_hint}</code> · Model: <code>{p.default_model || "default"}</code>
                  </div>
                </div>
                <button
                  onClick={() => handleDelete(p.provider)}
                  className="rounded-lg p-1.5 text-red-500 hover:bg-red-50"
                  title="Remove provider"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
