import React, { useState } from "react";
import { Send, ThumbsUp, ThumbsDown, RotateCcw } from "lucide-react";
import { api } from "../lib/api.js";

export default function PlaygroundPage({ platform, notify }) {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [conversationId, setConversationId] = useState(null);
  const [sending, setSending] = useState(false);

  if (!platform) return <div className="card p-8 text-sm text-slate-500">Select or create a platform first.</div>;

  const sendMessage = async (e) => {
    e.preventDefault();
    const text = input.trim();
    if (!text || sending) return;
    setInput("");
    setSending(true);

    const tempId = `tmp_${Date.now()}`;
    setMessages((m) => [
      ...m,
      { id: `u_${Date.now()}`, role: "user", content: text },
      { id: tempId, role: "assistant", content: "", citations: [], meta: null },
    ]);

    let acc = "";
    try {
      await api.streamChat(
        platform.widget_key,
        { message: text, conversation_id: conversationId, visitor_id: "admin_playground" },
        (event, data) => {
          if (event === "start" && data.conversation_id) {
            setConversationId(data.conversation_id);
          } else if (event === "token" && data.text) {
            acc += data.text;
            setMessages((m) => m.map((msg) => (msg.id === tempId ? { ...msg, content: acc } : msg)));
          } else if (event === "done") {
            setMessages((m) =>
              m.map((msg) =>
                msg.id === tempId
                  ? {
                      ...msg,
                      id: data.message_id,
                      content: data.answer || acc,
                      citations: data.citations || [],
                      meta: data,
                    }
                  : msg
              )
            );
          } else if (event === "error") {
            notify(data.detail || "Chat error", "error");
          }
        }
      );
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setSending(false);
    }
  };

  const rate = async (messageId, rating) => {
    try {
      await api.submitFeedback(platform.widget_key, messageId, rating, null);
      notify(rating === 1 ? "Marked helpful." : "Logged to Knowledge Gaps queue.");
    } catch {
      notify("Could not save feedback.", "error");
    }
  };

  return (
    <div className="flex h-[calc(100vh-5rem)] flex-col space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Agent Playground</h1>
          <p className="mt-0.5 text-sm text-slate-500">Test Hybrid RAG grounding, citations, confidence scores, and SSE streaming live.</p>
        </div>
        <button
          onClick={() => {
            setMessages([]);
            setConversationId(null);
          }}
          className="btn-secondary text-xs"
        >
          <RotateCcw className="h-3.5 w-3.5" /> Reset Chat
        </button>
      </div>

      <div className="card flex flex-1 flex-col overflow-hidden">
        <div className="flex-1 space-y-4 overflow-y-auto bg-slate-50 p-5">
          {messages.length === 0 && (
            <div className="rounded-xl border border-slate-200 bg-white p-4 text-sm text-slate-600">
              {platform.welcome_message}
            </div>
          )}
          {messages.map((m) => (
            <div key={m.id} className={`flex flex-col ${m.role === "user" ? "items-end" : "items-start"}`}>
              <div
                className={`max-w-[80%] rounded-xl px-4 py-2.5 text-sm leading-relaxed whitespace-pre-wrap ${
                  m.role === "user"
                    ? "bg-blue-600 text-white"
                    : "border border-slate-200 bg-white text-slate-900"
                }`}
              >
                {m.content || (sending ? "Thinking..." : "")}
              </div>

              {m.citations && m.citations.length > 0 && (
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {m.citations.map((c, i) => (
                    <a
                      key={i}
                      href={c.url?.startsWith("http") ? c.url : undefined}
                      target="_blank"
                      rel="noreferrer"
                      className="rounded-full border border-blue-100 bg-blue-50 px-2.5 py-0.5 text-[11px] font-medium text-blue-700"
                    >
                      {c.source_type === "golden_qa" ? "★ " : ""}
                      {c.title} ({Number(c.score).toFixed(2)})
                    </a>
                  ))}
                </div>
              )}

              {m.meta && (
                <div className="mt-1.5 flex items-center gap-3 text-[11px] text-slate-400">
                  <span>conf: {Number(m.meta.confidence_score).toFixed(3)}</span>
                  <span>{m.meta.latency_ms}ms</span>
                  {m.meta.provider_used && (
                    <span>
                      {m.meta.provider_used}/{m.meta.model_used}
                    </span>
                  )}
                  <button onClick={() => rate(m.id, 1)} className="hover:text-emerald-600" title="Helpful">
                    <ThumbsUp className="h-3.5 w-3.5" />
                  </button>
                  <button onClick={() => rate(m.id, -1)} className="hover:text-red-600" title="Needs work">
                    <ThumbsDown className="h-3.5 w-3.5" />
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>

        <form onSubmit={sendMessage} className="flex gap-2 border-t border-slate-200 bg-white p-3">
          <input
            className="input"
            placeholder="Ask something grounded in this platform's knowledge base..."
            value={input}
            onChange={(e) => setInput(e.target.value)}
          />
          <button type="submit" disabled={sending} className="btn-primary shrink-0">
            <Send className="h-4 w-4" /> Send
          </button>
        </form>
      </div>
    </div>
  );
}
