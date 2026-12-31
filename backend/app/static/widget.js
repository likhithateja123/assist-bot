/*!
 * OmniAgent Embeddable Chat Widget v1.0.0
 * Zero-dependency Vanilla JS with full Shadow DOM CSS isolation.
 * Usage:
 *   <script src="https://YOUR_API_HOST/static/widget.js" data-platform-key="pk_live_xxx" async></script>
 */
(function () {
  "use strict";

  if (window.__OMNIAGENT_LOADED__) return;
  window.__OMNIAGENT_LOADED__ = true;

  var scriptEl =
    document.currentScript ||
    document.querySelector('script[data-platform-key][src*="widget.js"]');

  if (!scriptEl) {
    console.warn("[OmniAgent] Script tag with data-platform-key not found.");
    return;
  }

  var platformKey = scriptEl.getAttribute("data-platform-key") || "";
  if (!platformKey) {
    console.warn("[OmniAgent] Missing data-platform-key attribute.");
    return;
  }

  var scriptOrigin = "";
  try {
    scriptOrigin = new URL(scriptEl.src, window.location.href).origin;
  } catch (_) {
    scriptOrigin = window.location.origin;
  }
  var apiHost = (
    scriptEl.getAttribute("data-api-host") || scriptOrigin
  ).replace(/\/+$/, "");

  var storagePrefix = "omniagent_" + platformKey.slice(-8) + "_";
  var visitorId = localStorage.getItem(storagePrefix + "visitor");
  if (!visitorId) {
    visitorId =
      "v_" +
      Date.now().toString(36) +
      "_" +
      Math.random().toString(36).slice(2, 10);
    localStorage.setItem(storagePrefix + "visitor", visitorId);
  }
  var conversationId = localStorage.getItem(storagePrefix + "conv") || null;

  var config = {
    bot_name: "OmniAgent",
    welcome_message: "Hi! How can I help you today?",
    primary_color: "#2563EB",
    avatar_url: null,
  };

  var isOpen = false;
  var isSending = false;

  // Create Shadow DOM host
  var host = document.createElement("div");
  host.id = "omniagent-widget-host";
  host.style.cssText =
    "position:fixed;bottom:20px;right:20px;z-index:2147483000;font-family:Inter,-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;";
  var shadow = host.attachShadow({ mode: "open" });

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function renderSafeMarkdown(text) {
    var html = escapeHtml(text);
    // Markdown links [label](https://...)
    html = html.replace(
      /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
      '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>'
    );
    // Raw URLs in parentheses (https://...)
    html = html.replace(
      /\((https?:\/\/[^\s)]+)\)/g,
      '(<a href="$1" target="_blank" rel="noopener noreferrer">source</a>)'
    );
    // Bold **text**
    html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    // Inline code `code`
    html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
    // Newlines
    html = html.replace(/\n/g, "<br/>");
    return html;
  }

  function buildStyles(accent) {
    return (
      ":host { all: initial; font-family: Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; color: #111827; }" +
      "*, *::before, *::after { box-sizing: border-box; }" +
      ".oa-launcher {" +
      "  width: 56px; height: 56px; border-radius: 9999px; border: none; cursor: pointer;" +
      "  background: " + accent + "; color: #fff; display: flex; align-items: center; justify-content: center;" +
      "  box-shadow: 0 10px 25px -5px rgba(15, 23, 42, 0.28); transition: transform 0.16s ease, box-shadow 0.16s ease;" +
      "}" +
      ".oa-launcher:hover { transform: translateY(-2px); box-shadow: 0 14px 30px -6px rgba(15, 23, 42, 0.34); }" +
      ".oa-panel {" +
      "  position: fixed; bottom: 88px; right: 20px; width: 380px; max-width: calc(100vw - 32px);" +
      "  height: 560px; max-height: calc(100vh - 116px); background: #ffffff; border-radius: 16px;" +
      "  border: 1px solid #e5e7eb; box-shadow: 0 20px 45px -12px rgba(15, 23, 42, 0.25);" +
      "  display: none; flex-direction: column; overflow: hidden;" +
      "}" +
      ".oa-panel.open { display: flex; }" +
      ".oa-header {" +
      "  background: " + accent + "; color: #ffffff; padding: 14px 16px;" +
      "  display: flex; align-items: center; justify-content: space-between; gap: 10px;" +
      "}" +
      ".oa-header-left { display: flex; align-items: center; gap: 10px; min-width: 0; }" +
      ".oa-avatar { width: 34px; height: 34px; border-radius: 9999px; background: rgba(255,255,255,0.22); object-fit: cover; display: flex; align-items: center; justify-content: center; font-weight: 700; font-size: 14px; flex-shrink: 0; }" +
      ".oa-title { font-size: 15px; font-weight: 600; line-height: 1.2; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }" +
      ".oa-subtitle { font-size: 11px; opacity: 0.88; margin-top: 2px; }" +
      ".oa-icon-btn { background: transparent; border: none; color: #fff; cursor: pointer; padding: 6px; border-radius: 8px; display: flex; align-items: center; justify-content: center; }" +
      ".oa-icon-btn:hover { background: rgba(255,255,255,0.16); }" +
      ".oa-messages { flex: 1; overflow-y: auto; padding: 16px; display: flex; flex-direction: column; gap: 12px; background: #f9fafb; }" +
      ".oa-msg-row { display: flex; flex-direction: column; max-width: 86%; }" +
      ".oa-msg-row.user { align-self: flex-end; align-items: flex-end; }" +
      ".oa-msg-row.assistant { align-self: flex-start; align-items: flex-start; }" +
      ".oa-bubble { padding: 10px 13px; border-radius: 14px; font-size: 13.5px; line-height: 1.5; word-wrap: break-word; }" +
      ".oa-msg-row.user .oa-bubble { background: " + accent + "; color: #fff; border-bottom-right-radius: 4px; }" +
      ".oa-msg-row.assistant .oa-bubble { background: #ffffff; color: #111827; border: 1px solid #e5e7eb; border-bottom-left-radius: 4px; }" +
      ".oa-bubble a { color: " + accent + "; text-decoration: underline; }" +
      ".oa-bubble code { background: #f3f4f6; padding: 1px 4px; border-radius: 4px; font-size: 12px; }" +
      ".oa-citations { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 6px; }" +
      ".oa-citation { font-size: 11px; color: #374151; background: #eef2ff; border: 1px solid #dbeafe; border-radius: 999px; padding: 2px 8px; text-decoration: none; max-width: 220px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }" +
      ".oa-citation:hover { background: #dbeafe; }" +
      ".oa-feedback { display: flex; align-items: center; gap: 6px; margin-top: 5px; }" +
      ".oa-fb-btn { background: transparent; border: 1px solid #e5e7eb; border-radius: 6px; padding: 2px 7px; font-size: 11px; color: #6b7280; cursor: pointer; }" +
      ".oa-fb-btn:hover { background: #f3f4f6; color: #111827; }" +
      ".oa-fb-btn.active { border-color: " + accent + "; color: " + accent + "; background: #eff6ff; }" +
      ".oa-note-box { margin-top: 6px; display: flex; gap: 4px; width: 100%; }" +
      ".oa-note-box input { flex: 1; font-size: 11.5px; padding: 5px 8px; border: 1px solid #d1d5db; border-radius: 6px; outline: none; }" +
      ".oa-note-box button { font-size: 11px; padding: 5px 8px; border: none; border-radius: 6px; background: " + accent + "; color: #fff; cursor: pointer; }" +
      ".oa-input-area { border-top: 1px solid #e5e7eb; background: #fff; padding: 10px 12px; display: flex; align-items: center; gap: 8px; }" +
      ".oa-input { flex: 1; border: 1px solid #d1d5db; border-radius: 10px; padding: 9px 12px; font-size: 13.5px; outline: none; color: #111827; font-family: inherit; }" +
      ".oa-input:focus { border-color: " + accent + "; }" +
      ".oa-send { background: " + accent + "; color: #fff; border: none; border-radius: 10px; padding: 9px 14px; font-size: 13px; font-weight: 600; cursor: pointer; }" +
      ".oa-send:disabled { opacity: 0.5; cursor: not-allowed; }" +
      ".oa-footer { font-size: 10px; color: #9ca3af; text-align: center; padding: 5px 0 7px; background: #fff; }"
    );
  }

  var styleEl = document.createElement("style");
  styleEl.textContent = buildStyles(config.primary_color);
  shadow.appendChild(styleEl);

  var container = document.createElement("div");
  container.innerHTML =
    '<div class="oa-panel" part="panel" role="dialog" aria-label="Chat Assistant">' +
    '  <div class="oa-header">' +
    '    <div class="oa-header-left">' +
    '      <div class="oa-avatar" id="oa-avatar">O</div>' +
    '      <div>' +
    '        <div class="oa-title" id="oa-title">OmniAgent</div>' +
    '        <div class="oa-subtitle">Grounded AI Assistant</div>' +
    "      </div>" +
    "    </div>" +
    '    <div style="display:flex;gap:4px;">' +
    '      <button class="oa-icon-btn" id="oa-reset" title="New conversation" aria-label="New conversation">' +
    '        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/></svg>' +
    "      </button>" +
    '      <button class="oa-icon-btn" id="oa-close" title="Close" aria-label="Close">' +
    '        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6 6 18M6 6l12 12"/></svg>' +
    "      </button>" +
    "    </div>" +
    "  </div>" +
    '  <div class="oa-messages" id="oa-messages"></div>' +
    '  <form class="oa-input-area" id="oa-form">' +
    '    <input class="oa-input" id="oa-input" type="text" placeholder="Ask a question..." autocomplete="off" />' +
    '    <button class="oa-send" id="oa-send" type="submit">Send</button>' +
    "  </form>" +
    '  <div class="oa-footer">Powered by OmniAgent</div>' +
    "</div>" +
    '<button class="oa-launcher" id="oa-launcher" aria-label="Open chat">' +
    '  <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>' +
    "</button>";
  shadow.appendChild(container);

  var panel = shadow.getElementById("oa-panel") || shadow.querySelector(".oa-panel");
  var launcher = shadow.getElementById("oa-launcher");
  var closeBtn = shadow.getElementById("oa-close");
  var resetBtn = shadow.getElementById("oa-reset");
  var messagesEl = shadow.getElementById("oa-messages");
  var form = shadow.getElementById("oa-form");
  var input = shadow.getElementById("oa-input");
  var sendBtn = shadow.getElementById("oa-send");
  var titleEl = shadow.getElementById("oa-title");
  var avatarEl = shadow.getElementById("oa-avatar");

  function applyBranding() {
    styleEl.textContent = buildStyles(config.primary_color || "#2563EB");
    titleEl.textContent = config.bot_name || "OmniAgent";
    if (config.avatar_url) {
      avatarEl.innerHTML =
        '<img src="' +
        escapeHtml(config.avatar_url) +
        '" alt="" style="width:100%;height:100%;border-radius:9999px;object-fit:cover;" />';
    } else {
      avatarEl.textContent = (config.bot_name || "O").charAt(0).toUpperCase();
    }
  }

  function scrollBottom() {
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function addMessage(role, content) {
    var row = document.createElement("div");
    row.className = "oa-msg-row " + role;
    var bubble = document.createElement("div");
    bubble.className = "oa-bubble";
    bubble.innerHTML = role === "user" ? escapeHtml(content) : renderSafeMarkdown(content);
    row.appendChild(bubble);
    messagesEl.appendChild(row);
    scrollBottom();
    return { row: row, bubble: bubble };
  }

  function sendFeedback(messageId, rating, note) {
    return fetch(apiHost + "/api/v1/messages/" + encodeURIComponent(messageId) + "/feedback", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Platform-Key": platformKey,
      },
      body: JSON.stringify({ rating: rating, correction_note: note || null }),
    }).catch(function () {});
  }

  function attachCitationsAndFeedback(row, meta) {
    if (meta.citations && meta.citations.length > 0) {
      var citWrap = document.createElement("div");
      citWrap.className = "oa-citations";
      meta.citations.forEach(function (c) {
        var isWeb = c.url && /^https?:\/\//.test(c.url);
        var el = document.createElement(isWeb ? "a" : "span");
        el.className = "oa-citation";
        el.textContent = c.source_type === "golden_qa" ? "✓ " + c.title : c.title;
        if (isWeb) {
          el.href = c.url;
          el.target = "_blank";
          el.rel = "noopener noreferrer";
        }
        citWrap.appendChild(el);
      });
      row.appendChild(citWrap);
    }

    if (meta.message_id) {
      var fbWrap = document.createElement("div");
      fbWrap.className = "oa-feedback";
      var upBtn = document.createElement("button");
      upBtn.type = "button";
      upBtn.className = "oa-fb-btn";
      upBtn.textContent = "👍 Helpful";
      var downBtn = document.createElement("button");
      downBtn.type = "button";
      downBtn.className = "oa-fb-btn";
      downBtn.textContent = "👎 Needs work";

      upBtn.addEventListener("click", function () {
        upBtn.classList.add("active");
        downBtn.classList.remove("active");
        sendFeedback(meta.message_id, 1, null);
      });

      downBtn.addEventListener("click", function () {
        downBtn.classList.add("active");
        upBtn.classList.remove("active");
        sendFeedback(meta.message_id, -1, null);
        if (!row.querySelector(".oa-note-box")) {
          var noteBox = document.createElement("div");
          noteBox.className = "oa-note-box";
          var noteInput = document.createElement("input");
          noteInput.placeholder = "Optional correction note...";
          var noteSend = document.createElement("button");
          noteSend.type = "button";
          noteSend.textContent = "Send";
          noteSend.addEventListener("click", function () {
            var val = noteInput.value.trim();
            if (val) {
              sendFeedback(meta.message_id, -1, val);
              noteBox.innerHTML = '<span style="font-size:11px;color:#059669;">Thanks! Logged for review.</span>';
            }
          });
          noteBox.appendChild(noteInput);
          noteBox.appendChild(noteSend);
          row.appendChild(noteBox);
        }
      });

      fbWrap.appendChild(upBtn);
      fbWrap.appendChild(downBtn);
      row.appendChild(fbWrap);
    }
    scrollBottom();
  }

  function showWelcome() {
    messagesEl.innerHTML = "";
    addMessage("assistant", config.welcome_message || "Hi! How can I help you today?");
  }

  function setOpen(next) {
    isOpen = next;
    panel.classList.toggle("open", isOpen);
    if (isOpen) {
      setTimeout(function () { input.focus(); }, 60);
    }
  }

  launcher.addEventListener("click", function () { setOpen(!isOpen); });
  closeBtn.addEventListener("click", function () { setOpen(false); });
  resetBtn.addEventListener("click", function () {
    conversationId = null;
    localStorage.removeItem(storagePrefix + "conv");
    showWelcome();
  });

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var text = input.value.trim();
    if (!text || isSending) return;

    input.value = "";
    addMessage("user", text);
    isSending = true;
    sendBtn.disabled = true;

    var assistantNode = addMessage("assistant", "...");
    var accText = "";

    fetch(apiHost + "/api/v1/chat/stream", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Platform-Key": platformKey,
      },
      body: JSON.stringify({
        message: text,
        conversation_id: conversationId,
        visitor_id: visitorId,
      }),
    })
      .then(function (resp) {
        if (!resp.ok || !resp.body) {
          throw new Error("HTTP " + resp.status);
        }
        var reader = resp.body.getReader();
        var decoder = new TextDecoder();
        var buffer = "";

        function pump() {
          return reader.read().then(function (result) {
            if (result.done) return;
            buffer += decoder.decode(result.value, { stream: true });
            var blocks = buffer.split("\n\n");
            buffer = blocks.pop() || "";

            blocks.forEach(function (block) {
              var eventName = "message";
              var dataLine = "";
              block.split("\n").forEach(function (line) {
                if (line.indexOf("event:") === 0) eventName = line.slice(6).trim();
                if (line.indexOf("data:") === 0) dataLine += line.slice(5).trim();
              });
              if (!dataLine) return;
              try {
                var parsed = JSON.parse(dataLine);
                if (eventName === "start" && parsed.conversation_id) {
                  conversationId = parsed.conversation_id;
                  localStorage.setItem(storagePrefix + "conv", conversationId);
                } else if (eventName === "token" && parsed.text) {
                  accText += parsed.text;
                  assistantNode.bubble.innerHTML = renderSafeMarkdown(accText);
                  scrollBottom();
                } else if (eventName === "done") {
                  if (parsed.conversation_id) {
                    conversationId = parsed.conversation_id;
                    localStorage.setItem(storagePrefix + "conv", conversationId);
                  }
                  assistantNode.bubble.innerHTML = renderSafeMarkdown(parsed.answer || accText);
                  attachCitationsAndFeedback(assistantNode.row, parsed);
                } else if (eventName === "error") {
                  assistantNode.bubble.textContent = parsed.detail || "Something went wrong.";
                }
              } catch (_) {}
            });
            return pump();
          });
        }
        return pump();
      })
      .catch(function (err) {
        assistantNode.bubble.textContent =
          "Unable to reach OmniAgent right now (" + err.message + ").";
      })
      .finally(function () {
        isSending = false;
        sendBtn.disabled = false;
      });
  });

  // Expose tiny public SDK API
  window.OmniAgent = {
    open: function () { setOpen(true); },
    close: function () { setOpen(false); },
    toggle: function () { setOpen(!isOpen); },
    reset: function () {
      conversationId = null;
      localStorage.removeItem(storagePrefix + "conv");
      showWelcome();
    },
  };

  function mount() {
    document.body.appendChild(host);
    showWelcome();
    fetch(apiHost + "/api/v1/widget/config?platform_key=" + encodeURIComponent(platformKey))
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (data) {
        if (data) {
          config = data;
          applyBranding();
          showWelcome();
        }
      })
      .catch(function () {});
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mount);
  } else {
    mount();
  }
})();
