import React, { useEffect, useState } from "react";
import { Globe, RefreshCw, Trash2, Upload, Plus, CheckCircle2 } from "lucide-react";
import { api } from "../lib/api.js";

export default function KnowledgePage({ platform, notify }) {
  const [tab, setTab] = useState("sources");
  const [sources, setSources] = useState([]);
  const [goldenQA, setGoldenQA] = useState([]);
  const [jobs, setJobs] = useState([]);

  const [siteForm, setSiteForm] = useState({ title: "", url: "", crawl_frequency: "weekly", max_pages: 25 });
  const [qaForm, setQaForm] = useState({ question: "", answer: "", source_url: "", priority: 30 });
  const [uploading, setUploading] = useState(false);

  const load = () => {
    if (!platform) return;
    api.listSources(platform.id).then(setSources).catch(() => {});
    api.listGoldenQA(platform.id).then(setGoldenQA).catch(() => {});
    api.listTrainingJobs(platform.id).then(setJobs).catch(() => {});
  };

  useEffect(load, [platform]);

  const addWebsite = async (e) => {
    e.preventDefault();
    try {
      await api.addWebsiteSource(platform.id, { ...siteForm, max_pages: Number(siteForm.max_pages), trigger_crawl: true });
      notify("Website crawl queued.");
      setSiteForm({ title: "", url: "", crawl_frequency: "weekly", max_pages: 25 });
      load();
    } catch (err) {
      notify(err.message, "error");
    }
  };

  const handleUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    try {
      const res = await api.uploadDocument(platform.id, file);
      notify(`Indexed "${res.title}" (${res.chunk_count} chunks).`);
      load();
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setUploading(false);
      e.target.value = "";
    }
  };

  const addQA = async (e) => {
    e.preventDefault();
    try {
      await api.createGoldenQA(platform.id, { ...qaForm, source_url: qaForm.source_url || null, priority: Number(qaForm.priority) });
      notify("Golden Q&A indexed with highest retrieval priority.");
      setQaForm({ question: "", answer: "", source_url: "", priority: 30 });
      load();
    } catch (err) {
      notify(err.message, "error");
    }
  };

  if (!platform) return <div className="card p-8 text-sm text-slate-500">Select or create a platform first.</div>;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Knowledge Base &amp; Ingestion</h1>
          <p className="mt-0.5 text-sm text-slate-500">Crawl websites (sitemap + Playwright fallback), upload docs, or manage Golden Q&amp;A.</p>
        </div>
        <div className="flex gap-1 rounded-lg border border-slate-200 bg-white p-1">
          {[
            { id: "sources", label: `Sources (${sources.length})` },
            { id: "qa", label: `Golden Q&A (${goldenQA.length})` },
            { id: "jobs", label: `Training Jobs (${jobs.length})` },
          ].map((t) => (
            <button
              key={t.id}
              onClick={() => setTab(t.id)}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition ${
                tab === t.id ? "bg-blue-600 text-white" : "text-slate-600 hover:bg-slate-100"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {tab === "sources" && (
        <div className="space-y-5">
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
            <form onSubmit={addWebsite} className="card space-y-3 p-5">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
                <Globe className="h-4 w-4 text-blue-600" /> Add Website Crawler
              </div>
              <input
                className="input"
                required
                placeholder="Title (e.g. Product Documentation)"
                value={siteForm.title}
                onChange={(e) => setSiteForm({ ...siteForm, title: e.target.value })}
              />
              <input
                className="input"
                required
                placeholder="https://docs.example.com"
                value={siteForm.url}
                onChange={(e) => setSiteForm({ ...siteForm, url: e.target.value })}
              />
              <div className="grid grid-cols-2 gap-3">
                <select
                  className="input"
                  value={siteForm.crawl_frequency}
                  onChange={(e) => setSiteForm({ ...siteForm, crawl_frequency: e.target.value })}
                >
                  <option value="manual">Manual Sync</option>
                  <option value="daily">Daily Re-crawl</option>
                  <option value="weekly">Weekly Re-crawl</option>
                </select>
                <input
                  type="number"
                  min={1}
                  max={500}
                  className="input"
                  value={siteForm.max_pages}
                  onChange={(e) => setSiteForm({ ...siteForm, max_pages: e.target.value })}
                  placeholder="Max pages"
                />
              </div>
              <button type="submit" className="btn-primary w-full">
                <Plus className="h-4 w-4" /> Add &amp; Crawl Website
              </button>
            </form>

            <div className="card flex flex-col justify-between p-5">
              <div>
                <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
                  <Upload className="h-4 w-4 text-blue-600" /> Upload Document
                </div>
                <p className="mt-1 text-xs text-slate-500">
                  Supports <strong>PDF</strong> (PyMuPDF), <strong>DOCX</strong>, <strong>TXT</strong>, <strong>MD</strong>, and <strong>CSV</strong>. Automatically chunked (~600 tokens, 120 overlap) and embedded into pgvector.
                </p>
              </div>
              <label className="mt-4 flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-300 bg-slate-50 px-4 py-8 text-center transition hover:border-blue-400">
                <Upload className="h-6 w-6 text-slate-400" />
                <span className="mt-2 text-xs font-medium text-slate-700">
                  {uploading ? "Parsing & Indexing..." : "Click to choose PDF, DOCX, TXT, MD, or CSV"}
                </span>
                <input type="file" className="hidden" accept=".pdf,.docx,.txt,.md,.markdown,.csv" onChange={handleUpload} disabled={uploading} />
              </label>
            </div>
          </div>

          <div className="card overflow-hidden">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs font-medium uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-4 py-3">Source</th>
                  <th className="px-4 py-3">Type</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Chunks</th>
                  <th className="px-4 py-3">Schedule</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {sources.length === 0 && (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-xs text-slate-500">
                      No knowledge sources indexed yet.
                    </td>
                  </tr>
                )}
                {sources.map((s) => (
                  <tr key={s.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3">
                      <div className="font-medium text-slate-900">{s.title}</div>
                      <div className="max-w-xs truncate text-xs text-slate-500">{s.source_uri}</div>
                    </td>
                    <td className="px-4 py-3 text-xs capitalize text-slate-600">{s.source_type}</td>
                    <td className="px-4 py-3">
                      <span
                        className={`badge ${
                          s.status === "indexed"
                            ? "bg-emerald-50 text-emerald-700"
                            : s.status === "failed"
                            ? "bg-red-50 text-red-700"
                            : "bg-amber-50 text-amber-700"
                        }`}
                      >
                        {s.status}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-700">{s.chunk_count}</td>
                    <td className="px-4 py-3 text-xs capitalize text-slate-600">{s.crawl_frequency}</td>
                    <td className="px-4 py-3 text-right">
                      {s.source_type === "website" && (
                        <button
                          onClick={async () => {
                            await api.triggerCrawl(platform.id, s.id);
                            notify("Incremental re-crawl queued (SHA-256 hash dedup enabled).");
                            load();
                          }}
                          className="mr-1 rounded-lg p-1.5 text-slate-600 hover:bg-slate-200/70"
                          title="Re-crawl now"
                        >
                          <RefreshCw className="h-4 w-4" />
                        </button>
                      )}
                      <button
                        onClick={async () => {
                          await api.deleteSource(platform.id, s.id);
                          notify("Source deleted.");
                          load();
                        }}
                        className="rounded-lg p-1.5 text-red-500 hover:bg-red-50"
                        title="Delete"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "qa" && (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
          <form onSubmit={addQA} className="card space-y-3 p-5">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
              <CheckCircle2 className="h-4 w-4 text-emerald-600" /> Add Golden Q&amp;A Pair
            </div>
            <input
              className="input"
              required
              placeholder="Canonical user question..."
              value={qaForm.question}
              onChange={(e) => setQaForm({ ...qaForm, question: e.target.value })}
            />
            <textarea
              rows={4}
              className="input"
              required
              placeholder="Authoritative verified answer..."
              value={qaForm.answer}
              onChange={(e) => setQaForm({ ...qaForm, answer: e.target.value })}
            />
            <div className="grid grid-cols-2 gap-3">
              <input
                className="input"
                placeholder="Reference URL (optional)"
                value={qaForm.source_url}
                onChange={(e) => setQaForm({ ...qaForm, source_url: e.target.value })}
              />
              <input
                type="number"
                min={1}
                max={100}
                className="input"
                value={qaForm.priority}
                onChange={(e) => setQaForm({ ...qaForm, priority: e.target.value })}
              />
            </div>
            <button type="submit" className="btn-primary w-full">Save &amp; Index Golden Answer</button>
          </form>

          <div className="card space-y-3 p-5">
            <h2 className="text-sm font-semibold text-slate-900">Verified Golden Answers ({goldenQA.length})</h2>
            {goldenQA.length === 0 && <p className="text-xs text-slate-500">No Golden Q&amp;A pairs added yet.</p>}
            <div className="space-y-3">
              {goldenQA.map((q) => (
                <div key={q.id} className="rounded-lg border border-slate-200 p-3.5">
                  <div className="flex items-start justify-between gap-2">
                    <div className="text-sm font-medium text-slate-900">{q.question}</div>
                    <button
                      onClick={async () => {
                        await api.deleteGoldenQA(platform.id, q.id);
                        notify("Deleted Golden Q&A.");
                        load();
                      }}
                      className="text-red-500 hover:text-red-700"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                  <p className="mt-1 text-xs text-slate-600">{q.answer}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {tab === "jobs" && (
        <div className="card overflow-hidden">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 bg-slate-50 text-xs font-medium uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-4 py-3">Job Type</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Pages Processed</th>
                <th className="px-4 py-3">Skipped (Unchanged)</th>
                <th className="px-4 py-3">Chunks Created</th>
                <th className="px-4 py-3">Error</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {jobs.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-xs text-slate-500">
                    No training jobs recorded yet.
                  </td>
                </tr>
              )}
              {jobs.map((j) => (
                <tr key={j.id}>
                  <td className="px-4 py-3 text-xs font-medium text-slate-900">{j.job_type}</td>
                  <td className="px-4 py-3">
                    <span
                      className={`badge ${
                        j.status === "completed"
                          ? "bg-emerald-50 text-emerald-700"
                          : j.status === "failed"
                          ? "bg-red-50 text-red-700"
                          : "bg-blue-50 text-blue-700"
                      }`}
                    >
                      {j.status}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-700">{j.pages_processed}</td>
                  <td className="px-4 py-3 text-xs text-slate-700">{j.pages_skipped}</td>
                  <td className="px-4 py-3 text-xs text-slate-700">{j.chunks_created}</td>
                  <td className="max-w-xs truncate px-4 py-3 text-xs text-red-600">{j.error_log || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
