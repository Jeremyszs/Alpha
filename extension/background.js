// Deskai Bridge: connects this Chrome to the Deskai agent on the same PC
// (ws://127.0.0.1:8766) so it can work in the tabs you already have open.
// The agent sends commands; this worker runs them and replies. It never sends
// commands of its own, and it only talks to localhost.

const AGENT = "ws://127.0.0.1:8766/";
let ws = null;
let retry = 1000;

function connect() {
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
  try {
    ws = new WebSocket(AGENT);
  } catch {
    return schedule();
  }
  ws.onopen = () => {
    retry = 1000;
    send({ type: "hello", version: chrome.runtime.getManifest().version });
    chrome.action.setBadgeText({ text: "" });
    chrome.action.setTitle({ title: "Deskai Bridge: connected" });
  };
  ws.onmessage = async (event) => {
    let msg;
    try {
      msg = JSON.parse(event.data);
    } catch {
      return;
    }
    if (msg.type === "ping") return send({ type: "pong" });
    try {
      const result = await handle(msg);
      send({ id: msg.id, ok: true, result });
    } catch (err) {
      send({ id: msg.id, ok: false, error: String((err && err.message) || err) });
    }
  };
  ws.onclose = () => {
    ws = null;
    chrome.action.setBadgeText({ text: "off" });
    chrome.action.setBadgeBackgroundColor({ color: "#8e8e93" });
    chrome.action.setTitle({ title: "Deskai Bridge: Deskai is not running" });
    schedule();
  };
  ws.onerror = () => {};
}

function schedule() {
  setTimeout(connect, retry);
  retry = Math.min(retry * 2, 15000);
}

function send(obj) {
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(obj));
}

// A service worker can be stopped while Deskai is off; the alarm wakes it to retry.
chrome.alarms.create("deskai-reconnect", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(connect);
chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
connect();

// ---------------------------------------------------------------- commands

async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (!tab) throw new Error("No Chrome tab is open.");
  return tab;
}

async function focus(tab) {
  await chrome.windows.update(tab.windowId, { focused: true });
  await chrome.tabs.update(tab.id, { active: true });
}

function waitForLoad(tabId, timeout = 15000) {
  return new Promise((resolve) => {
    const done = () => {
      chrome.tabs.onUpdated.removeListener(listener);
      clearTimeout(timer);
      resolve();
    };
    const listener = (id, info) => {
      if (id === tabId && info.status === "complete") done();
    };
    const timer = setTimeout(done, timeout);
    chrome.tabs.onUpdated.addListener(listener);
  });
}

async function run(tab, func, args = []) {
  try {
    const [res] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func, args });
    return res ? res.result : undefined;
  } catch (err) {
    throw new Error(`Can't work inside this page (${tab.url.split("/")[2] || tab.url}). Chrome blocks extensions on its own pages and the Web Store.`);
  }
}

async function handle(msg) {
  switch (msg.type) {
    case "open": {
      let tab;
      if (msg.newTab) {
        tab = await chrome.tabs.create({ url: msg.url, active: true });
      } else {
        tab = await activeTab();
        await chrome.tabs.update(tab.id, { url: msg.url });
      }
      await focus(tab);
      await waitForLoad(tab.id);
      const fresh = await chrome.tabs.get(tab.id);
      return { url: fresh.url, title: fresh.title };
    }
    case "read": {
      const tab = await activeTab();
      return await run(tab, readPage, [msg.maxChars || 4000]);
    }
    case "click": {
      const tab = await activeTab();
      const label = await run(tab, clickElement, [msg.element || 0, msg.text || ""]);
      await new Promise((r) => setTimeout(r, 700));
      const fresh = await chrome.tabs.get(tab.id);
      if (fresh.status === "loading") await waitForLoad(tab.id, 10000);
      return { clicked: label, url: (await chrome.tabs.get(tab.id)).url };
    }
    case "type": {
      const tab = await activeTab();
      const done = await run(tab, typeInto, [msg.element || 0, msg.label || "", msg.text || "", !!msg.submit]);
      if (msg.submit) {
        await new Promise((r) => setTimeout(r, 700));
        if ((await chrome.tabs.get(tab.id)).status === "loading") await waitForLoad(tab.id, 10000);
      }
      return { typed: done };
    }
    case "tabs": {
      const tabs = await chrome.tabs.query({ lastFocusedWindow: true });
      if (msg.action === "list") return tabs.map((t, i) => ({ index: i, title: t.title, url: t.url, active: t.active }));
      const target = tabs[msg.index];
      if (!target) throw new Error(`There is no tab ${msg.index}.`);
      if (msg.action === "switch") {
        await focus(target);
        return { title: target.title };
      }
      await chrome.tabs.remove(target.id);
      return { closed: target.title };
    }
    case "nav": {
      const tab = await activeTab();
      if (msg.action === "back") await chrome.tabs.goBack(tab.id);
      else if (msg.action === "forward") await chrome.tabs.goForward(tab.id);
      else if (msg.action === "reload") await chrome.tabs.reload(tab.id);
      else await run(tab, (dy) => window.scrollBy({ top: dy, behavior: "smooth" }), [msg.action === "scroll_up" ? -700 : 700]);
      await new Promise((r) => setTimeout(r, 400));
      return { url: (await chrome.tabs.get(tab.id)).url };
    }
    case "focus": {
      await focus(await activeTab());
      return {};
    }
    default:
      throw new Error(`Unknown command ${msg.type}`);
  }
}

// ---------------------------------------------------------------- page functions
// These run inside the page, so they must be self-contained.

function readPage(maxChars) {
  const sel = 'a[href],button,input,textarea,select,[role=button],[role=link],[role=tab],[role=menuitem],[role=option],[contenteditable=true],summary';
  document.querySelectorAll("[data-dk]").forEach((e) => e.removeAttribute("data-dk"));
  const out = [];
  let n = 0;
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    if (r.width < 2 || r.height < 2 || st.visibility === "hidden" || st.display === "none") continue;
    if (r.bottom < 0 || r.top > innerHeight * 3) continue;
    n += 1;
    el.setAttribute("data-dk", n);
    const label = (el.getAttribute("aria-label") || el.innerText || el.value || el.placeholder || el.title || el.name || "")
      .trim().replace(/\s+/g, " ").slice(0, 70);
    const type = el.type ? `:${el.type}` : "";
    out.push(`[${n}] ${el.tagName.toLowerCase()}${type} ${label}`);
    if (n >= 150) break;
  }
  const text = (document.body ? document.body.innerText : "").replace(/\s+/g, " ").slice(0, maxChars);
  return { url: location.href, title: document.title, text, elements: out.join("\n") };
}

function clickElement(index, text) {
  let el = index ? document.querySelector(`[data-dk="${index}"]`) : null;
  if (!el && text) {
    const want = text.trim().toLowerCase();
    const candidates = [...document.querySelectorAll('a,button,[role=button],[role=link],[role=tab],[role=menuitem],input[type=submit],summary')];
    el = candidates.find((c) => (c.innerText || c.value || c.getAttribute("aria-label") || "").trim().toLowerCase() === want)
      || candidates.find((c) => (c.innerText || c.value || c.getAttribute("aria-label") || "").toLowerCase().includes(want));
  }
  if (!el) throw new Error(index ? "That element number is stale; read the page again." : `Nothing clickable says "${text}".`);
  el.scrollIntoView({ block: "center" });
  el.click();
  return (el.innerText || el.value || el.getAttribute("aria-label") || el.tagName).trim().slice(0, 60);
}

function typeInto(index, label, text, submit) {
  let el = index ? document.querySelector(`[data-dk="${index}"]`) : null;
  if (!el && label) {
    const want = label.toLowerCase();
    el = [...document.querySelectorAll("input,textarea,[contenteditable=true]")].find((c) =>
      [c.placeholder, c.getAttribute("aria-label"), c.name, c.id, c.labels && c.labels[0] && c.labels[0].innerText]
        .filter(Boolean).some((v) => v.toLowerCase().includes(want)));
  }
  if (!el) el = document.activeElement && document.activeElement !== document.body ? document.activeElement : null;
  if (!el) throw new Error("Couldn't find that field; read the page again.");
  el.scrollIntoView({ block: "center" });
  el.focus();
  if (el.isContentEditable) {
    document.execCommand("selectAll", false);
    document.execCommand("insertText", false, text);
  } else {
    // the native setter makes React and similar frameworks notice the change
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value").set.call(el, text);
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }
  if (submit) {
    if (el.form && el.form.requestSubmit) {
      el.form.requestSubmit(); // synthetic Enter never submits a form, so submit it directly
    } else {
      // search boxes in web apps usually listen for Enter themselves
      const opts = { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true };
      el.dispatchEvent(new KeyboardEvent("keydown", opts));
      el.dispatchEvent(new KeyboardEvent("keypress", opts));
      el.dispatchEvent(new KeyboardEvent("keyup", opts));
    }
  }
  return true;
}
