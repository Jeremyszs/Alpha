// Alpha Web Workflow Teach Bar — minimal non-intrusive Shadow DOM badge while recording.
(() => {
  if (globalThis.__deskaiTeachBarLoaded) return;
  globalThis.__deskaiTeachBarLoaded = true;

  const HOST_ID = "deskai-teach-bar-host";
  let hostEl = null;
  let labelEl = null;
  let stopBtn = null;

  function ensureMounted() {
    if (hostEl && hostEl.isConnected) return;
    hostEl = document.createElement("div");
    hostEl.id = HOST_ID;
    hostEl.setAttribute("data-deskai-ui", "true");
    hostEl.setAttribute("tabindex", "-1");
    hostEl.style.cssText = [
      "position: fixed",
      "right: 16px",
      "bottom: 16px",
      "z-index: 2147483647",
      "pointer-events: none",
      "margin: 0",
      "padding: 0",
    ].join(";");

    const shadow = hostEl.attachShadow({ mode: "closed" });
    const style = document.createElement("style");
    style.textContent = `
      .bar {
        pointer-events: auto;
        display: inline-flex;
        align-items: center;
        gap: 8px;
        padding: 6px 8px 6px 12px;
        border-radius: 999px;
        background: rgba(11, 11, 13, 0.94);
        border: 1px solid rgba(255, 255, 255, 0.14);
        box-shadow: 0 8px 24px rgba(0, 0, 0, 0.42);
        backdrop-filter: blur(12px);
        -webkit-backdrop-filter: blur(12px);
        color: #f5f5f7;
        font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif;
        font-size: 12px;
        line-height: 1;
        letter-spacing: -0.01em;
        user-select: none;
      }
      .dot {
        width: 8px;
        height: 8px;
        border-radius: 50%;
        background: #ff3b30;
        box-shadow: 0 0 8px rgba(255, 59, 48, 0.75);
        animation: deskai-pulse 1.4s ease-in-out infinite;
        flex-shrink: 0;
      }
      @keyframes deskai-pulse {
        0%, 100% { opacity: 1; transform: scale(1); }
        50% { opacity: 0.45; transform: scale(0.85); }
      }
      @media (prefers-reduced-motion: reduce) {
        .dot { animation: none; }
      }
      .label {
        font-weight: 500;
        white-space: nowrap;
      }
      .stop {
        appearance: none;
        border: 1px solid rgba(255, 59, 48, 0.42);
        background: rgba(255, 59, 48, 0.18);
        color: #ff6961;
        border-radius: 999px;
        padding: 4px 10px;
        font-family: inherit;
        font-size: 11px;
        font-weight: 600;
        line-height: 1;
        cursor: pointer;
        transition: background 120ms ease, color 120ms ease, border-color 120ms ease;
      }
      .stop:hover:not(:disabled) {
        background: rgba(255, 59, 48, 0.32);
        border-color: rgba(255, 59, 48, 0.65);
        color: #ffffff;
      }
      .stop:focus-visible {
        outline: 2px solid #007cf7;
        outline-offset: 2px;
      }
      .stop:disabled {
        opacity: 0.65;
        cursor: default;
      }
    `;

    const bar = document.createElement("div");
    bar.className = "bar";
    bar.setAttribute("role", "status");
    bar.setAttribute("aria-live", "polite");

    const dot = document.createElement("span");
    dot.className = "dot";
    dot.setAttribute("aria-hidden", "true");

    labelEl = document.createElement("span");
    labelEl.className = "label";
    labelEl.textContent = "Alpha Recording";

    stopBtn = document.createElement("button");
    stopBtn.className = "stop";
    stopBtn.type = "button";
    stopBtn.textContent = "Stop";
    stopBtn.setAttribute("aria-label", "Stop Alpha workflow recording");
    stopBtn.addEventListener("click", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      if (stopBtn.disabled) return;
      stopBtn.disabled = true;
      stopBtn.textContent = "Stopping…";
      chrome.runtime.sendMessage({ type: "deskai_stop_recording" }).catch(() => {
        unmount();
      });
    });

    bar.append(dot, labelEl, stopBtn);
    shadow.append(style, bar);
    (document.documentElement || document.body)?.appendChild(hostEl);
  }

  function unmount() {
    if (hostEl && hostEl.isConnected) {
      hostEl.remove();
    }
    hostEl = null;
    labelEl = null;
    stopBtn = null;
  }

  function render(active, events) {
    if (!active) {
      unmount();
      return;
    }
    ensureMounted();
    if (labelEl) {
      const n = Number.isFinite(events) && events > 0 ? Math.floor(events) : 0;
      labelEl.textContent = n > 0 ? `Alpha Recording · ${n}` : "Alpha Recording";
    }
    if (stopBtn && stopBtn.disabled) {
      stopBtn.disabled = false;
      stopBtn.textContent = "Stop";
    }
  }

  chrome.runtime.onMessage.addListener((msg) => {
    if (msg && msg.type === "deskai_recording_state") {
      render(Boolean(msg.active), msg.events ?? 0);
    }
  });

  chrome.runtime.sendMessage({ type: "deskai_get_recording" })
    .then((res) => {
      if (res && res.active) render(true, res.events ?? 0);
    })
    .catch(() => {});
})();
