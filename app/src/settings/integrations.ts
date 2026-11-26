import { iconSvg, Plug } from "../icons";
import { requestMcpServers, send } from "./bus";
import {
  CHECK,
  CROSS,
  esc,
  labelHtml,
  type McpEditorState,
  type McpTransport,
  requestRender,
  type SettingsPageModule,
  state,
} from "./state";

export function formatKvLines(map: Record<string, string> | undefined, sep = "="): string {
  if (!map) return "";
  return Object.entries(map).map(([k, v]) => `${k}${sep}${v}`).join("\n");
}

export function parseKvLines(raw: string, allowColon = false): Record<string, string> {
  const out: Record<string, string> = {};
  for (const line of raw.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    const eqIdx = trimmed.indexOf("=");
    const colIdx = allowColon ? trimmed.indexOf(":") : -1;
    let idx = -1;
    if (eqIdx > 0 && colIdx > 0) idx = Math.min(eqIdx, colIdx);
    else if (eqIdx > 0) idx = eqIdx;
    else if (colIdx > 0) idx = colIdx;
    if (idx > 0) {
      const key = trimmed.slice(0, idx).trim();
      const val = trimmed.slice(idx + 1).trim();
      if (key) out[key] = val;
    }
  }
  return out;
}

export function buildMcpPayload(ed: McpEditorState): { name: string; server: Record<string, unknown> } | { error: string } {
  const name = ed.name.trim();
  if (!name) return { error: "Please enter a server name." };
  const base: Record<string, unknown> = {
    transport: ed.transport,
    enabled: ed.enabled,
    safe_tools: ed.safeTools,
  };
  if (ed.transport === "stdio") {
    const command = ed.command.trim();
    if (!command) return { error: "Please enter a command for this local stdio server." };
    const args = ed.argsText.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    const env = parseKvLines(ed.envText, false);
    return { name, server: { ...base, command, args, env } };
  }
  const url = ed.url.trim();
  if (!url) return { error: "Please enter a URL for this remote MCP server." };
  const headers = parseKvLines(ed.headersText, true);
  return { name, server: { ...base, url, headers } };
}

function renderMcpEditor(ed: McpEditorState): string {
  const title = ed.mode === "edit" ? `Edit “${ed.oldName || ed.name || "Server"}”` : "Add MCP Server";
  const isStdio = ed.transport === "stdio";
  const probingDraft = state.mcpProbing === "__draft__";
  const probeBox = ed.probeResult
    ? `<div class="activity-notice"><span class="badge ${ed.probeResult.ok ? "ok" : "bad"}">${ed.probeResult.ok ? CHECK : CROSS}</span><span>${esc(ed.probeResult.message)}</span></div>`
    : "";
  const transportBtns = ([
    ["stdio", "Local (stdio)"],
    ["http", "Remote HTTP"],
    ["sse", "Remote SSE"],
  ] as [McpTransport, string][]).map(([val, label]) =>
    `<button type="button" data-mcp-transport="${val}" aria-pressed="${ed.transport === val}">${esc(label)}</button>`
  ).join("");

  const transportFields = isStdio
    ? `<label class="wf-ed-field"><span>Command</span><input class="field" id="mcp-ed-command" data-mcp-field="command" value="${esc(ed.command)}" placeholder="e.g. npx, uvx, python" spellcheck="false"></label>
       <label class="wf-ed-field"><span>Arguments (one per line)</span><textarea class="area mcp-ed-area" data-mcp-field="argsText" rows="3" placeholder="-y&#10;@modelcontextprotocol/server-filesystem&#10;C:/Users/you/Documents" spellcheck="false">${esc(ed.argsText)}</textarea></label>
       <label class="wf-ed-field"><span>Environment variables (KEY=VALUE, one per line)</span><textarea class="area mcp-ed-area" data-mcp-field="envText" rows="2" placeholder="API_TOKEN=..." spellcheck="false">${esc(ed.envText)}</textarea></label>`
    : `<label class="wf-ed-field"><span>Server URL</span><input class="field" id="mcp-ed-url" data-mcp-field="url" value="${esc(ed.url)}" placeholder="https://mcp.example.com/mcp" spellcheck="false"></label>
       <label class="wf-ed-field"><span>HTTP headers (Header: Value, one per line)</span><textarea class="area mcp-ed-area" data-mcp-field="headersText" rows="2" placeholder="Authorization: Bearer ..." spellcheck="false">${esc(ed.headersText)}</textarea></label>`;

  return `<div class="row stack mcp-editor">
    <div class="wf-chat-head">
      <div class="row-label"><span>${esc(title)}</span></div>
      <div class="row-control">
        <button class="btn btn-small" type="button" data-action="mcp-ed-probe" ${probingDraft || !state.socket ? "disabled" : ""}>${probingDraft ? "Testing…" : "Test Connection"}</button>
        <button class="btn btn-small" type="button" data-action="mcp-ed-cancel">Cancel</button>
        <button class="btn btn-small btn-primary" type="button" data-action="mcp-ed-save" ${state.socket ? "" : "disabled"}>Save Server</button>
      </div>
    </div>
    <div class="mcp-ed-grid">
      <label class="wf-ed-field"><span>Server name</span><input class="field" id="mcp-ed-name" data-mcp-field="name" value="${esc(ed.name)}" placeholder="e.g. filesystem, github" spellcheck="false"></label>
      <div class="wf-ed-field"><span>Transport</span><div class="segmented" role="group" aria-label="MCP transport">${transportBtns}</div></div>
    </div>
    ${transportFields}
    ${probeBox}
  </div>`;
}

function renderMcpServerRows(): string {
  if (state.mcpServers === null) {
    return `<div class="row"><small class="empty">${state.socket ? "Loading MCP servers…" : "Start the assistant to manage MCP servers."}</small></div>`;
  }
  if (state.mcpServers.length === 0) {
    return `<div class="row"><small class="empty">No MCP servers configured. Click Add Server above to connect a local stdio or remote HTTP/SSE server.</small></div>`;
  }
  return state.mcpServers.map((s) => {
    const statusLabel = s.status === "connected"
      ? "Connected"
      : s.status === "error"
        ? "Error"
        : s.status === "disabled"
          ? "Disabled"
          : "Disconnected";
    const badgeState = s.status === "connected" ? "live" : s.status === "error" ? "muted" : "silent";
    const endpoint = s.transport === "stdio"
      ? [s.command, ...(s.args ?? [])].filter(Boolean).join(" ")
      : s.url;
    const isProbing = state.mcpProbing === s.name;
    const expanded = state.mcpExpanded.has(s.name);
    const toolCountLabel = `${s.tool_count} ${s.tool_count === 1 ? "tool" : "tools"}`;

    const toolsBody = s.tools.length === 0
      ? `<div class="mcp-tool-list"><small class="empty">No tools discovered yet. Click Test Connection to inspect this server's tools.</small></div>`
      : `<div class="mcp-tool-list">${s.tools.map((t) => `
          <div class="mcp-tool-row">
            <div class="mcp-tool-info">
              <span class="mcp-tool-name">${esc(t.name)}</span>
              ${t.description ? `<span class="mcp-tool-desc">${esc(t.description)}</span>` : ""}
            </div>
            <div class="segmented mcp-safe-toggle" role="group" aria-label="Safety policy for ${esc(t.name)}">
              <button type="button" data-mcp-tool-server="${esc(s.name)}" data-mcp-tool-name="${esc(t.name)}" data-mcp-tool-safe="0" aria-pressed="${!t.safe}" ${state.socket ? "" : "disabled"}>Require confirmation</button>
              <button type="button" data-mcp-tool-server="${esc(s.name)}" data-mcp-tool-name="${esc(t.name)}" data-mcp-tool-safe="1" aria-pressed="${t.safe}" ${state.socket ? "" : "disabled"}>Always safe</button>
            </div>
          </div>`).join("")}</div>`;

    return `<div class="row stack mcp-item${s.enabled ? "" : " mcp-disabled"}">
      <div class="mcp-card-top">
        <div class="mcp-card-meta">
          <div class="mem-head">
            <span class="mic-state" data-state="${badgeState}">${esc(statusLabel)}</span>
            <span class="mcp-transport" data-transport="${esc(s.transport)}">${esc(s.transport)}</span>
            <span class="mem-key">${esc(s.name)}</span>
            <span class="mcp-tool-count">${esc(toolCountLabel)}</span>
          </div>
          ${endpoint ? `<code class="mcp-endpoint" title="${esc(endpoint)}">${esc(endpoint)}</code>` : ""}
          ${s.status === "error" && s.error ? `<p class="mcp-error">${esc(s.error)}</p>` : ""}
        </div>
        <div class="mcp-card-actions">
          <input class="switch" type="checkbox" role="switch" data-mcp-toggle="${esc(s.name)}" ${s.enabled ? "checked" : ""} ${state.socket ? "" : "disabled"} aria-label="Enable ${esc(s.name)}">
          <button class="btn btn-small" type="button" data-mcp-probe="${esc(s.name)}" ${isProbing || !state.socket ? "disabled" : ""}>${isProbing ? "Testing…" : "Test Connection"}</button>
          <button class="btn btn-small" type="button" data-mcp-edit="${esc(s.name)}">Edit</button>
          <button class="btn btn-small btn-danger-ghost" type="button" data-mcp-delete="${esc(s.name)}" ${state.socket ? "" : "disabled"}>Delete</button>
        </div>
      </div>
      <details class="mcp-tools-details" data-mcp-details="${esc(s.name)}" ${expanded ? "open" : ""}>
        <summary>Discovered tools (${s.tool_count})</summary>
        ${toolsBody}
      </details>
    </div>`;
  }).join("");
}

export const integrationsPage: SettingsPageModule = {
  page: {
    id: "integrations",
    title: "Integrations",
    blurb: "Connect local or remote MCP servers to extend Alpha with extra tools.",
    tint: "#0a84ff",
    icon: iconSvg(Plug),
    groups: [
      {
        title: "MCP Servers",
        note: "Saved to mcp.json at the project root. Every MCP tool requires your confirmation by default unless you explicitly mark it Always safe.",
        fields: [{ kind: "custom", id: "mcp-controls" }],
      },
      {
        title: "Configured servers",
        note: "Expand any server to inspect its discovered tools and choose which ones can run without asking.",
        fields: [{ kind: "custom", id: "mcp-list" }],
      },
    ],
  },

  renderCustom(id) {
    if (id === "mcp-controls") {
      const total = state.mcpServers?.length ?? 0;
      const connected = (state.mcpServers ?? []).filter((s) => s.status === "connected").length;
      const subtitle = state.mcpServers === null
        ? (state.socket ? "Loading MCP servers…" : "Start the assistant to manage MCP servers.")
        : total === 0
          ? "No MCP servers configured yet."
          : `${connected} connected · ${total} ${total === 1 ? "server" : "servers"}`;
      const notice = state.mcpNotice
        ? `<div class="row"><div class="activity-notice" style="flex:1"><span class="badge ${state.mcpNotice.ok ? "ok" : "bad"}">${state.mcpNotice.ok ? CHECK : CROSS}</span><span>${esc(state.mcpNotice.message)}</span></div></div>`
        : "";
      const toolbar = `<div class="row">
        ${labelHtml("Servers", subtitle)}
        <div class="row-control">
          <button class="btn btn-small btn-primary" type="button" data-action="mcp-new">Add Server</button>
          <button class="btn btn-small" type="button" data-action="mcp-reload" ${state.mcpReloading || !state.socket ? "disabled" : ""}>${state.mcpReloading ? "Reconnecting…" : "Reconnect All"}</button>
          <button class="btn btn-small" type="button" data-action="refresh-mcp" ${state.socket ? "" : "disabled"}>Refresh</button>
        </div>
      </div>`;
      const editorHtml = state.mcpEditor ? renderMcpEditor(state.mcpEditor) : "";
      return `${toolbar}${notice}${editorHtml}`;
    }
    if (id === "mcp-list") {
      return renderMcpServerRows();
    }
    return undefined;
  },

  onEnter() {
    requestMcpServers();
  },

  onInput(el) {
    if (el instanceof HTMLInputElement && el.dataset.mcpToggle) {
      const name = el.dataset.mcpToggle;
      state.mcpNotice = null;
      send({ type: "mcp_toggle_server", name, enabled: el.checked });
      return true;
    }
    if (state.mcpEditor) {
      const mcpField = el.dataset.mcpField as keyof Pick<McpEditorState, "name" | "command" | "argsText" | "envText" | "url" | "headersText"> | undefined;
      if (mcpField) {
        state.mcpEditor[mcpField] = el.value;
        return true;
      }
    }
    return false;
  },

  onClick(t) {
    const mcpSummary = t.closest<HTMLElement>("details[data-mcp-details] > summary");
    if (mcpSummary) {
      const details = mcpSummary.parentElement as HTMLDetailsElement;
      const name = details.dataset.mcpDetails!;
      if (details.open) state.mcpExpanded.delete(name);
      else state.mcpExpanded.add(name);
      return true;
    }
    const mcpTransportBtn = t.closest<HTMLButtonElement>("[data-mcp-transport]");
    if (mcpTransportBtn && state.mcpEditor) {
      state.mcpEditor.transport = mcpTransportBtn.dataset.mcpTransport as McpTransport;
      state.mcpEditor.probeResult = null;
      requestRender();
      return true;
    }
    const mcpSafeBtn = t.closest<HTMLButtonElement>("[data-mcp-tool-safe]");
    if (mcpSafeBtn) {
      const server = mcpSafeBtn.dataset.mcpToolServer!;
      const tool = mcpSafeBtn.dataset.mcpToolName!;
      const safe = mcpSafeBtn.dataset.mcpToolSafe === "1";
      state.mcpNotice = null;
      send({ type: "mcp_set_tool_safe", server, tool, safe });
      return true;
    }
    const mcpProbeBtn = t.closest<HTMLButtonElement>("[data-mcp-probe]");
    if (mcpProbeBtn) {
      const name = mcpProbeBtn.dataset.mcpProbe!;
      state.mcpProbing = name;
      state.mcpNotice = null;
      state.mcpExpanded.add(name);
      send({ type: "mcp_probe", name });
      requestRender();
      return true;
    }
    const mcpEditBtn = t.closest<HTMLButtonElement>("[data-mcp-edit]");
    if (mcpEditBtn) {
      const name = mcpEditBtn.dataset.mcpEdit!;
      const item = state.mcpServers?.find((s) => s.name === name);
      if (item) {
        state.mcpEditor = {
          mode: "edit",
          oldName: item.name,
          name: item.name,
          transport: item.transport,
          enabled: item.enabled,
          command: item.command,
          argsText: (item.args ?? []).join("\n"),
          envText: formatKvLines(item.env, "="),
          url: item.url,
          headersText: formatKvLines(item.headers, ": "),
          safeTools: [...(item.safe_tools ?? [])],
          probeResult: null,
        };
        state.mcpNotice = null;
        requestRender();
        (document.getElementById("mcp-ed-name") as HTMLInputElement | null)?.focus();
      }
      return true;
    }
    const mcpDeleteBtn = t.closest<HTMLButtonElement>("[data-mcp-delete]");
    if (mcpDeleteBtn) {
      const name = mcpDeleteBtn.dataset.mcpDelete!;
      if (confirm(`Delete MCP server “${name}”?`)) {
        state.mcpNotice = null;
        send({ type: "mcp_delete_server", name });
      }
      return true;
    }
    const action = t.closest<HTMLButtonElement>("[data-action]")?.dataset.action;
    if (action === "refresh-mcp") {
      requestMcpServers();
      return true;
    }
    if (action === "mcp-reload") {
      if (!state.socket || state.mcpReloading) return true;
      state.mcpReloading = true;
      state.mcpNotice = null;
      send({ type: "mcp_reload" });
      requestRender();
      return true;
    }
    if (action === "mcp-new") {
      state.mcpEditor = {
        mode: "create",
        oldName: null,
        name: "",
        transport: "stdio",
        enabled: true,
        command: "",
        argsText: "",
        envText: "",
        url: "",
        headersText: "",
        safeTools: [],
        probeResult: null,
      };
      state.mcpNotice = null;
      requestRender();
      (document.getElementById("mcp-ed-name") as HTMLInputElement | null)?.focus();
      return true;
    }
    if (action === "mcp-ed-cancel") {
      state.mcpEditor = null;
      if (state.mcpProbing === "__draft__") state.mcpProbing = null;
      requestRender();
      return true;
    }
    if (action === "mcp-ed-probe" && state.mcpEditor) {
      const built = buildMcpPayload(state.mcpEditor);
      if ("error" in built) {
        state.mcpEditor.probeResult = { ok: false, message: built.error, tools: [] };
        requestRender();
        return true;
      }
      state.mcpProbing = "__draft__";
      state.mcpEditor.probeResult = null;
      send({ type: "mcp_probe", server: built.server });
      requestRender();
      return true;
    }
    if (action === "mcp-ed-save" && state.mcpEditor) {
      const built = buildMcpPayload(state.mcpEditor);
      if ("error" in built) {
        state.mcpNotice = { ok: false, message: built.error };
        requestRender();
        return true;
      }
      send({
        type: "mcp_save_server",
        name: built.name,
        old_name: state.mcpEditor.oldName ?? "",
        server: built.server,
      });
      state.mcpEditor = null;
      if (state.mcpProbing === "__draft__") state.mcpProbing = null;
      requestRender();
      return true;
    }
    return false;
  },
};
