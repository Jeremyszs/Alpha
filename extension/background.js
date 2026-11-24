// Deskai Bridge authenticates the local agent automatically via Chrome Native Messaging.

const NATIVE_HOST = "com.deskai.bridge";
const HEX_KEY = /^[a-f0-9]{64}$/;
let ws = null;
let connecting = false;
let state = "Waiting for Deskai";

async function setState(next, badge) {
  state = next;
  await chrome.action.setBadgeText({ text: badge });
  await chrome.action.setTitle({ title: `Deskai Bridge: ${next}` });
}

const hex = (bytes) => Array.from(new Uint8Array(bytes), (n) => n.toString(16).padStart(2, "0")).join("");

async function authenticate(socket, secret) {
  const key = await crypto.subtle.importKey("raw",
    Uint8Array.from(secret.match(/../g), (byte) => parseInt(byte, 16)),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign", "verify"]);
  const clientNonce = hex(crypto.getRandomValues(new Uint8Array(32)));
  const message = (role, serverNonce) =>
    new TextEncoder().encode(`deskai-browser-v1:${role}:${clientNonce}:${serverNonce}`);
  // Only the first challenge on this socket can be authenticated.
  let phase = "challenge";
  let ticket = null;
  let lastRead = null;
  let listedTabs = new Map();
  let nextTabNumber = 0;
  socket.onmessage = async (event) => {
    if (socket !== ws) return;
    let msg;
    try {
      msg = JSON.parse(event.data);
      if (!msg || typeof msg !== "object") throw new Error("Invalid message");
      if (phase === "challenge") {
        phase = "verifying";
        if (msg.type !== "challenge" || typeof msg.nonce !== "string" || !HEX_KEY.test(msg.nonce)
            || typeof msg.proof !== "string" || !HEX_KEY.test(msg.proof)
            || !await crypto.subtle.verify("HMAC", key,
              Uint8Array.from(msg.proof.match(/../g), (byte) => parseInt(byte, 16)), message("agent", msg.nonce))) {
          throw new Error("Deskai could not be verified");
        }
        const proof = hex(await crypto.subtle.sign("HMAC", key, message("extension", msg.nonce)));
        phase = "ready";
        socket.send(JSON.stringify({ type: "authenticate", proof }));
      } else if (phase === "ready" && msg.type === "ready") {
        phase = "connected";
        await setState("Connected", "");
      } else if (phase === "connected") {
        if (msg.type === "ping") return socket.send(JSON.stringify({ type: "pong" }));
        if (!Number.isSafeInteger(msg.id)) return;
        const send = (reply) => {
          if (socket === ws && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(reply));
        };
        try {
          let result;
          if (msg.type === "inspect") {
            ticket = null;
            const inspected = await inspect(msg, lastRead);
            ticket = inspected.ticket;
            result = inspected.metadata;
          } else if (msg.type === "click" || msg.type === "type") {
            const target = ticket;
            ticket = null;
            result = await act(msg, target);
          } else if (msg.type === "read") {
            ticket = null;
            lastRead = null;
            const snapshot = await readActive(msg.maxChars);
            lastRead = snapshot.document;
            result = snapshot.result;
          } else if (msg.type === "tabs" && msg.action === "list") {
            const snapshot = new Map();
            listedTabs = snapshot;
            const tabs = await chrome.tabs.query({ lastFocusedWindow: true });
            result = [];
            for (const [tab, documentId] of await Promise.all(tabs.map(async (tab) => [tab, await grantedDocument(tab)]))) {
              if (!documentId) continue;
              const index = nextTabNumber++;
              snapshot.set(index, { id: tab.id, windowId: tab.windowId, url: tab.url, documentId });
              result.push({ index, title: tab.title ?? "", url: tab.url, active: tab.active });
            }
          } else {
            result = await handle(msg, listedTabs);
          }
          send({ id: msg.id, ok: true, result });
        } catch (err) {
          send({ id: msg.id, ok: false, error: String(err.message || err) });
        }
      } else {
        throw new Error("Unexpected bridge message");
      }
    } catch {
      socket.close();
    }
  };
  socket.send(JSON.stringify({ type: "hello", nonce: clientNonce }));
}

function validPairing(pairing) {
  return pairing?.extensionId === chrome.runtime.id
    && typeof pairing.secret === "string" && HEX_KEY.test(pairing.secret)
    && Number.isInteger(pairing.port) && pairing.port >= 1 && pairing.port <= 65535;
}

async function fetchPairing() {
  try {
    const reply = await chrome.runtime.sendNativeMessage(NATIVE_HOST, { type: "get_pairing" });
    return reply?.ok && validPairing(reply.pairing) ? reply.pairing : null;
  } catch {
    return null;
  }
}

let retryTimer = null;
function scheduleReconnect(delayMs = 5000) {
  if (retryTimer) clearTimeout(retryTimer);
  retryTimer = setTimeout(() => {
    retryTimer = null;
    void connect();
  }, delayMs);
}

async function connect() {
  if (ws || connecting) return;
  connecting = true;
  let pairing = null;
  try {
    pairing = await fetchPairing();
  } finally {
    connecting = false;
  }
  if (ws) return;
  if (!pairing) {
    await setState("Waiting for Deskai", "off");
    scheduleReconnect(5000);
    return;
  }
  const socket = new WebSocket(`ws://127.0.0.1:${pairing.port}/`);
  ws = socket;
  socket.onopen = () => authenticate(socket, pairing.secret).catch(() => socket.close());
  socket.onclose = () => {
    if (ws !== socket) return;
    ws = null;
    void setState("Waiting for Deskai", "off");
    scheduleReconnect(5000);
  };
  // An unauthenticated or unresponsive listener must not keep the slot busy.
  setTimeout(() => {
    if (ws === socket && state !== "Connected") socket.close();
  }, 6000);
}

// Clicking the toolbar icon triggers an immediate reconnect if Deskai was just started.
chrome.action.onClicked.addListener(() => void connect());

// An alarm wakes the service worker when the desktop assistant was not running.
chrome.alarms.create("deskai-reconnect", { periodInMinutes: 1 });
chrome.alarms.onAlarm.addListener(() => void connect());
chrome.runtime.onStartup.addListener(() => void connect());
chrome.runtime.onInstalled.addListener(() => void connect());
void connect();

// ---------------------------------------------------------------- commands

async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (!tab) throw new Error("No Chrome tab is open.");
  return tab;
}

// Only normal HTTP(S) pages are scriptable; chrome://, file://, and extension pages are excluded.
function granted(tab) {
  return Number.isInteger(tab.id) && /^https?:\/\//.test(tab.url ?? "") && !tab.pendingUrl && tab.status !== "loading";
}

function requireGrant(tab) {
  if (!granted(tab)) throw new Error("Open an HTTP or HTTPS web page first.");
  return tab;
}

async function grantedDocument(tab) {
  if (!granted(tab)) return null;
  const [probe] = await chrome.scripting.executeScript({ target: { tabId: tab.id },
    func: (url) => location.href === url, args: [tab.url] }).catch(() => []);
  return probe?.result === true ? probe.documentId : null;
}

async function focus(tab) {
  await chrome.windows.update(tab.windowId, { focused: true });
  await chrome.tabs.update(tab.id, { active: true });
}

async function run(tab, func, args = [], documentId) {
  const target = documentId ? { tabId: tab.id, documentIds: [documentId] } : { tabId: tab.id };
  const [res] = await chrome.scripting.executeScript({ target, func, args }).catch(() => {
    throw new Error("Could not access this tab (only HTTP/HTTPS web pages are supported). If the page changed, read it again.");
  });
  if (!res?.result) throw new Error("The page changed; read it again.");
  if (res.result.error) throw new Error(res.result.error);
  return res;
}

async function inspect(msg, lastRead) {
  if (!["click", "type"].includes(msg.action)) throw new Error("Unknown inspection action.");
  const tab = await activeTab();
  if (msg.element && lastRead?.tabId !== tab.id) throw new Error("Read the current tab before using an element number.");
  const id = crypto.randomUUID();
  const { result, documentId } = await run(tab, pageCommand,
    ["inspect", msg.action, msg.element, msg.match, id], msg.element ? lastRead.documentId : undefined);
  if (!documentId) throw new Error("Could not identify the inspected document.");
  return { ticket: { id, action: msg.action, tabId: tab.id, documentId }, metadata: { ...result, ticket: id } };
}

async function act(msg, ticket) {
  if (!ticket || ticket.id !== msg.ticket || ticket.action !== msg.type) {
    throw new Error("The inspected target expired; read the page again.");
  }
  if (msg.type === "type" && (typeof msg.text !== "string" || typeof msg.submit !== "boolean")) {
    throw new Error("Invalid text or submit flag.");
  }
  const tab = await activeTab();
  if (tab.id !== ticket.tabId) throw new Error("The browser tab changed; read the page again.");
  const { result } = await run(tab, pageCommand,
    ["act", msg.type, 0, "", ticket.id, msg.text ?? "", msg.submit ?? false], ticket.documentId);
  return result;
}

async function readActive(limit) {
  const tab = await activeTab();
  const maxChars = Number.isSafeInteger(limit) ? Math.max(0, Math.min(limit, 40000)) : 4000;
  const { result, documentId } = await run(tab, pageCommand, ["read", "", maxChars]);
  if (!documentId) throw new Error("Could not identify the browser document.");
  return { result, document: { tabId: tab.id, documentId } };
}

async function handle(msg, listedTabs) {
  switch (msg.type) {
    case "open": {
      const url = new URL(msg.url);
      if (!["http:", "https:"].includes(url.protocol) || /[\x00-\x20\x7f-\x9f]/.test(msg.url)) {
        throw new Error("Only HTTP and HTTPS URLs without raw whitespace or controls are supported.");
      }
      if (msg.newTab !== false) {
        const created = await chrome.tabs.create({ url: url.href, active: true });
        if (created?.windowId) {
          await chrome.windows.update(created.windowId, { focused: true }).catch(() => {});
        }
      } else {
        const tab = await activeTab();
        await chrome.tabs.update(tab.id, { url: url.href, active: true });
        if (tab?.windowId) {
          await chrome.windows.update(tab.windowId, { focused: true }).catch(() => {});
        }
      }
      return {};
    }
    case "tabs": {
      if (!Number.isSafeInteger(msg.index) || !["switch", "close"].includes(msg.action)) {
        throw new Error("Invalid Chrome tab action or number.");
      }
      const entry = listedTabs.get(msg.index);
      if (!entry) throw new Error("This Chrome tab list expired; list tabs again.");
      const target = await chrome.tabs.get(entry.id).catch(() => null);
      if (!target || !granted(target) || target.windowId !== entry.windowId || target.url !== entry.url) {
        throw new Error("The listed Chrome tab changed or lost access; list tabs again.");
      }
      if (await grantedDocument(target) !== entry.documentId || listedTabs.get(msg.index) !== entry) {
        throw new Error("The listed Chrome document changed; list tabs again.");
      }
      // ponytail: Chrome has no document-conditional close API, so check just before using the stable tab ID.
      listedTabs.delete(msg.index);
      if (msg.action === "switch") await focus(target);
      else await chrome.tabs.remove(target.id);
      return { title: target.title ?? "" };
    }
    case "nav": {
      const tab = requireGrant(await activeTab());
      if (!["back", "forward", "reload", "scroll_down", "scroll_up"].includes(msg.action)) {
        throw new Error("Unknown browser navigation action.");
      }
      await run(tab, (action, expected) => {
        if (location.href !== expected) return { error: "The active tab changed; no navigation requested." };
        if (action === "back") history.back();
        else if (action === "forward") history.forward();
        else if (action === "reload") location.reload();
        else window.scrollBy({ top: action === "scroll_up" ? -700 : 700, behavior: "smooth" });
        return true;
      }, [msg.action, tab.url]);
      return {};
    }
    default:
      throw new Error(`Unknown command ${msg.type}`);
  }
}

// ---------------------------------------------------------------- page functions
// These run inside the page, so they must be self-contained.

function pageCommand(phase, action, index, match, ticket, text, submit) {
  if (location.protocol !== "http:" && location.protocol !== "https:") {
    return { error: "Browser tools are only available on HTTP and HTTPS pages." };
  }
  // The default isolated world keeps element references out of page JavaScript.
  const state = globalThis.__deskaiPage ??= {};
  const clickable = 'a[href],button,input,textarea,select,[role=button],[role=link],[role=tab],'
    + '[role=menuitem],[role=option],[contenteditable],summary';
  const editable = 'input,textarea,[contenteditable]';
  const textInput = new Set(["text", "password", "email", "tel", "url", "search", "number"]);
  const tidy = (value) => (value || "").normalize("NFKC").replace(/\s+/g, " ").trim();
  const visible = (el) => {
    const box = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return box.width >= 2 && box.height >= 2 && style.visibility === "visible" && style.display !== "none";
  };
  const allowed = (el) => el instanceof HTMLElement && el.isConnected && visible(el)
    && !el.matches(":disabled") && !el.closest('[inert],[aria-disabled="true"]')
    && (action !== "type" ? el.matches(clickable)
      : !el.readOnly && (el.isContentEditable || el instanceof HTMLTextAreaElement
        || (el instanceof HTMLInputElement && textInput.has(el.type))));

  function describe(el) {
    const type = el instanceof HTMLButtonElement || el instanceof HTMLInputElement
      ? el.type : el.tagName.toLowerCase();
    const labelRefs = (el.getAttribute("aria-labelledby") || "").trim().split(/\s+/).filter(Boolean);
    const labels = [...labelRefs.map((id) => document.getElementById(id)?.innerText),
      ...Array.from(el.labels || [], (label) => label.innerText), el.getAttribute("aria-label"),
      el.isContentEditable ? "" : el.innerText, el.getAttribute("alt"), el.getAttribute("placeholder"), el.title];
    // Button captions are metadata; text field values and editable contents are not.
    if (el instanceof HTMLInputElement && ["button", "submit", "reset"].includes(type)) labels.push(el.value);
    labels.push(el.getAttribute("aria-description"), el.getAttribute("data-placeholder"));
    const names = labels.map(tidy).filter(Boolean);
    const signals = [...names, tidy(el.name), tidy(el.id)].filter(Boolean).join(" ");
    return { label: (names[0] || "").slice(0, 120), signals: signals.slice(0, 2048), type,
      autocomplete: tidy(el.getAttribute("autocomplete")) || tidy(el.form?.getAttribute("autocomplete")),
      submits: !!el.form && ["submit", "image"].includes(type),
      uncertain: signals.length > 2048 || names.length === 0 };
  }

  const stale = { error: "The inspected target changed or expired; read the page again." };
  const fingerprint = (el, data) => JSON.stringify([data, location.href, el.getAttribute("role"),
    el.href, el.getAttribute("target"), el.getAttribute("formaction"), el.getAttribute("formmethod"),
    el.form?.action, el.form?.method, el.form?.target, el.form?.enctype, !!el.form?.noValidate]);

  if (phase === "read") {
    state.target = null;
    state.numbered = [];
    const out = [];
    for (const el of document.querySelectorAll(clickable)) {
      if (!allowed(el)) continue;
      const box = el.getBoundingClientRect();
      if (box.bottom < 0 || box.top > innerHeight * 3) continue;
      const data = describe(el);
      state.numbered.push({ el, form: el.form, stamp: fingerprint(el, data) });
      out.push(`[${state.numbered.length}] ${el.tagName.toLowerCase()}:${data.type} ${data.label}`);
      if (out.length >= 150) break;
    }
    const text = (document.body?.innerText || "").replace(/\s+/g, " ").slice(0, index);
    return { url: location.href, title: document.title, text, elements: out.join("\n") };
  }

  if (phase === "inspect") {
    state.target = null;
    let el;
    if (index) {
      const previous = state.numbered?.[index - 1];
      if (!previous || !allowed(previous.el)) return stale;
      el = previous.el;
      if (el.form !== previous.form || fingerprint(el, describe(el)) !== previous.stamp) return stale;
    } else if (match?.trim()) {
      const want = tidy(match).toLowerCase();
      const candidates = Array.from(document.querySelectorAll(action === "click" ? clickable : editable))
        .filter(allowed).map((node) => [node, describe(node)]);
      const exact = candidates.filter(([, data]) => data.label.toLowerCase() === want);
      const found = exact.length ? exact : candidates.filter(([, data]) => data.signals.toLowerCase().includes(want));
      if (found.length !== 1) return { error: "No unique matching control; read the page and use its number." };
      el = found[0][0];
    } else if (action === "type") {
      el = document.activeElement;
    }
    if (!allowed(el)) return stale;
    const data = describe(el);
    state.target = { ticket, action, el, form: el.form, stamp: fingerprint(el, data), expires: Date.now() + 90000 };
    return data;
  }

  const picked = state.target;
  state.target = null;
  if (phase !== "act" || !picked || picked.ticket !== ticket || picked.action !== action
      || Date.now() > picked.expires) return stale;
  const { el, form } = picked;
  const unchanged = () => allowed(el) && el.form === form && picked.stamp === fingerprint(el, describe(el));
  if (!unchanged()) return stale;
  if (submit && !form) return { error: "Only fields in a native HTML form support explicit submission; nothing was typed." };
  el.scrollIntoView({ block: "center" });
  if (action === "click") {
    if (!unchanged()) return stale;
    const { label } = describe(el);
    el.click();
    return { clicked: label, url: location.href };
  }

  el.focus();
  if (document.activeElement !== el || !unchanged()) return stale;
  if (el.isContentEditable) {
    document.execCommand("selectAll", false);
    if (document.activeElement !== el || !unchanged()) return stale;
    if (!document.execCommand("insertText", false, text)) return { error: "Could not edit this browser field." };
  } else {
    const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value").set.call(el, text);
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }
  if (submit) {
    if (!unchanged()) return { error: "Typed, but the target or form changed; Deskai did not request submission." };
    if (!form.noValidate && !HTMLFormElement.prototype.checkValidity.call(form)) {
      return { error: "Typed, but the form did not pass browser validation; Deskai did not request submission." };
    }
    if (!unchanged()) return { error: "Typed, but form validation changed the target; Deskai did not request submission." };
    HTMLFormElement.prototype.requestSubmit.call(form);
  }
  return { typed: true };
}
