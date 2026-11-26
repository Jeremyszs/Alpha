import { iconSvg, ShieldCheck } from "../icons";
import { registerApprovalsUpdater, requestApprovals, requestVault, send } from "./bus";
import {
  $,
  CHECK,
  CROSS,
  esc,
  EYE,
  labelHtml,
  MINUS,
  requestRender,
  set,
  type SettingsPageModule,
  state,
  type VaultEditorState,
} from "./state";

export function updateApprovals(): void {
  if (typeof document === "undefined") return;
  const list = document.getElementById("approval-list");
  if (!list) return;
  const refresh = $<HTMLButtonElement>("refresh-approvals");
  const revokeAll = $<HTMLButtonElement>("revoke-all-approvals");
  const busy = state.approvalRequest !== undefined;
  const enabled = !!state.socket && !busy && !!state.approvals?.length;
  refresh.disabled = !state.socket;
  refresh.setAttribute("aria-disabled", String(busy));
  revokeAll.setAttribute("aria-disabled", String(!state.socket || busy || !(state.approvals?.length || state.approvalStatus)));

  const status = $("approval-status");
  const count = state.approvals?.length ?? 0;
  status.textContent = !state.socket ? "Start the assistant to manage standing approvals."
    : state.approvalStatus || (count ? `${count} standing ${count === 1 ? "approval" : "approvals"}`
      : "No standing approvals. Rules appear here when you choose Always allow.");
  const focused = list.contains(document.activeElement) ? (document.activeElement as HTMLElement).dataset.revokeApproval : undefined;
  list.innerHTML = (state.approvals ?? []).map(({ id, scope, target, created_at }) => `
    <li class="row safety-row">
      <div class="row-label"><span><bdi>${esc(target)}</bdi></span>
        <small>Scope: <bdi>${esc(scope)}</bdi> · Added <time datetime="${esc(created_at)}">${esc(new Date(created_at).toLocaleString())}</time></small></div>
      <button class="btn btn-danger-ghost" type="button" data-revoke-approval="${esc(id)}"
        aria-label="Revoke ${esc(scope)} approval for ${esc(target)}" aria-disabled="${!enabled}">Revoke</button>
    </li>`).join("");
  if (focused !== undefined) {
    const button = Array.from(list.querySelectorAll<HTMLButtonElement>("[data-revoke-approval]"))
      .find((el) => el.dataset.revokeApproval === focused);
    (button ?? refresh).focus({ preventScroll: !!button });
  } else if (document.activeElement === revokeAll && !count && !state.approvalStatus) {
    refresh.focus();
  }
}

registerApprovalsUpdater(updateApprovals);

function renderVault(): string {
  const readyCount = (state.vaultProviders ?? []).filter((p) => p.ready).length;
  const subtitle = state.vaultProviders === null
    ? (state.socket ? "Detecting password managers…" : "Start the assistant to manage secret vaults")
    : `${readyCount} ${readyCount === 1 ? "provider" : "providers"} ready`;
  const notice = state.vaultNotice
    ? `<div class="row"><div class="activity-notice" style="flex:1"><span class="badge ${state.vaultNotice.ok ? "ok" : "bad"}">${state.vaultNotice.ok ? CHECK : CROSS}</span><span>${esc(state.vaultNotice.message)}</span></div></div>`
    : "";
  const header = `<div class="row">${labelHtml("Connected providers", subtitle)}<div class="row-control">
    <button class="btn btn-small btn-primary" type="button" data-action="vault-new-entry" ${state.socket ? "" : "disabled"}>Add Local Entry</button>
    <button class="btn btn-small" type="button" data-action="refresh-vault" ${state.socket ? "" : "disabled"}>Refresh</button>
  </div></div>`;

  const providerRows = state.vaultProviders === null
    ? `<div class="row"><small class="empty">${state.socket ? "Checking 1Password, Bitwarden, Proton Pass, and Local DPAPI Vault…" : "Start the assistant to detect password managers."}</small></div>`
    : state.vaultProviders.map((p) => {
        const st = !p.installed ? "silent" : p.enabled ? "live" : "muted";
        const badge = !p.installed ? "Not found" : p.enabled ? "Ready" : "Disabled";
        return `<div class="row vault-provider-row">
          <div class="row-label">
            <span>${esc(p.name)} ${p.cli ? `<code class="wf-slug">${esc(p.cli)}</code>` : ""}</span>
            <small>${esc(p.detail)}</small>
          </div>
          <div class="row-control">
            <span class="mic-state" data-state="${st}">${esc(badge)}</span>
            <input class="switch" type="checkbox" role="switch" data-vault-toggle="${esc(p.id)}" ${p.enabled ? "checked" : ""} ${!p.installed || !state.socket ? "disabled" : ""} aria-label="Enable ${esc(p.name)}">
          </div>
        </div>`;
      }).join("");

  const ed = state.vaultEditor;
  const editorHtml = ed
    ? `<div class="row stack vault-editor">
        <div class="wf-ed-head"><strong>Add Local DPAPI Credential</strong></div>
        <div class="vault-ed-grid">
          <input class="field" id="vault-ed-name" data-vault-field="name" value="${esc(ed.name)}" placeholder="Entry name (e.g. GitHub, AWS Console)" spellcheck="false" autocomplete="off">
          <input class="field" id="vault-ed-username" data-vault-field="username" value="${esc(ed.username)}" placeholder="Username or email (optional)" spellcheck="false" autocomplete="off">
          <input class="field" id="vault-ed-url" data-vault-field="url" value="${esc(ed.url)}" placeholder="Website URL (optional)" spellcheck="false" autocomplete="off">
          <div class="row-control secret" style="width:100%">
            <input class="field" id="vault-ed-secret" type="password" data-vault-field="secret" value="${esc(ed.secret)}" placeholder="Password or secret (encrypted with Windows DPAPI)" spellcheck="false" autocomplete="new-password" style="width:100%">
            <button class="reveal" type="button" data-reveal aria-label="Show secret">${EYE}</button>
          </div>
        </div>
        <div class="wf-ed-actions">
          <button class="btn btn-small" type="button" data-action="vault-ed-cancel">Cancel</button>
          <button class="btn btn-small btn-primary" type="button" data-action="vault-ed-save" ${state.socket ? "" : "disabled"}>Encrypt &amp; Save</button>
        </div>
      </div>`
    : "";

  const entries = state.vaultEntries ?? [];
  const entryRows = entries.length > 0
    ? `<div class="row stack">
        <div class="row-label"><span>Local Vault entries (${entries.length})</span><small>Encrypted with Windows DPAPI — secret values are never displayed here or sent to the LLM</small></div>
        <div class="vault-entry-list">${entries.map((ent) => `
          <div class="vault-entry-row">
            <div class="vault-entry-info">
              <span class="vault-entry-name">${esc(ent.name)}</span>
              <small class="vault-entry-meta">${esc([ent.username, ent.url].filter(Boolean).join(" · ") || "Encrypted secret saved")}</small>
            </div>
            <button class="btn btn-small btn-danger-ghost" type="button" data-vault-delete="${esc(ent.name)}" ${state.socket ? "" : "disabled"}>Delete</button>
          </div>`).join("")}
        </div>
      </div>`
    : "";

  return `${header}${notice}${editorHtml}${providerRows}${entryRows}`;
}

export const privacyPage: SettingsPageModule = {
  page: {
    id: "privacy",
    title: "Privacy & Safety",
    blurb: "What the assistant may touch.",
    tint: "#007aff",
    icon: iconSvg(ShieldCheck),
    groups: [
      {
        title: "Folders it can change",
        note: "Moving, deleting, extracting and writing files only works inside these folders. Deleted files go to Alpha's trash and can be undone. Leave empty for Desktop, Documents, Downloads, Pictures, Music and Videos.",
        fields: [{ kind: "custom", id: "folders" }],
      },
      {
        title: "Action confirmations",
        note: "When Alpha asks before an action, answer by voice, in the dock, or here in Settings. Always allow appears only for eligible actions. Text on web pages and in files is treated as data, not instructions.",
        fields: [],
      },
      {
        title: "Standing Approvals",
        note: "These rules let Alpha skip a confirmation for a specific target. Revoke a rule to make Alpha ask again.",
        fields: [{ kind: "custom", id: "approvals" }],
      },
      {
        title: "Secret Vault & Password Managers",
        note: "Connect 1Password (op), Bitwarden (bw), Proton Pass (pass-cli), or use the Windows DPAPI-encrypted Local Vault (~/.deskai/vault.bin). Credentials are injected locally after confirmation and are never sent to the LLM or logs.",
        fields: [{ kind: "custom", id: "vault" }],
      },
      {
        title: "Chrome",
        note: "Load the Alpha extension folder in chrome://extensions (Developer mode). Alpha pairs and connects automatically via Chrome Native Messaging. Chrome actions that require confirmation still ask unless a standing approval applies.",
        fields: [{ kind: "custom", id: "extension" }],
      },
    ],
  },

  renderCustom(id) {
    if (id === "folders") {
      const folders = (state.values.DESKAI_ALLOWLIST ?? "").split(";").map((s) => s.trim()).filter(Boolean);
      const rows = folders.map((f, i) => `<div class="row"><div class="folder" style="flex:1"><code>${esc(f)}</code>
          <button class="remove" type="button" data-remove="${i}" aria-label="Remove ${esc(f)}">${MINUS}</button></div></div>`).join("");
      return `${rows || `<div class="row"><small class="empty">Using the default folders.</small></div>`}
        <div class="row"><input class="field" id="new-folder" placeholder="C:\\Users\\you\\Projects" style="flex:1;width:auto" spellcheck="false">
          <button class="btn btn-small" type="button" data-action="add-folder">Add Folder</button></div>`;
    }
    if (id === "approvals") {
      return `<div class="row safety-row">
          <p class="empty" id="approval-status" role="status"></p>
          <div class="safety-actions">
            <button class="btn" type="button" id="refresh-approvals">Refresh</button>
            <button class="btn btn-danger-ghost" type="button" id="revoke-all-approvals">Revoke all</button>
          </div>
        </div>
        <ul class="approval-list" id="approval-list" aria-label="Standing approvals" role="list"></ul>`;
    }
    if (id === "vault") return renderVault();
    if (id === "extension") {
      return `<div class="row">${labelHtml("Alpha Bridge extension")}
          <div class="row-control"><span id="bridge-state" class="mic-state" data-state="${state.extension ? "live" : "silent"}">${state.extension ? "Connected" : "Not connected"}</span>
            <button class="btn btn-small" type="button" data-open="extension">Show Folder</button></div></div>`;
    }
    return undefined;
  },

  afterRender() {
    updateApprovals();
  },

  onEnter() {
    requestApprovals({ type: "get_approvals" });
    requestVault();
  },

  onInput(el) {
    if (el instanceof HTMLInputElement && el.dataset.vaultToggle) {
      const provider = el.dataset.vaultToggle;
      state.vaultNotice = null;
      send({ type: "vault_toggle_provider", provider, enabled: el.checked });
      return true;
    }
    if (state.vaultEditor) {
      const vField = el.dataset.vaultField as keyof VaultEditorState | undefined;
      if (vField) {
        state.vaultEditor[vField] = el.value;
        return true;
      }
    }
    return false;
  },

  onClick(t) {
    const approvalButton = t.closest<HTMLButtonElement>("#refresh-approvals, #revoke-all-approvals, [data-revoke-approval]");
    if (approvalButton) {
      if (approvalButton.getAttribute("aria-disabled") === "true") return true;
      if (approvalButton.id === "refresh-approvals") requestApprovals({ type: "get_approvals" });
      else if (approvalButton.id === "revoke-all-approvals") requestApprovals({ type: "revoke_all_approvals" });
      else if (approvalButton.dataset.revokeApproval) requestApprovals({ type: "revoke_approval", id: approvalButton.dataset.revokeApproval });
      return true;
    }
    const remove = t.closest<HTMLButtonElement>("[data-remove]");
    if (remove) {
      const list = (state.values.DESKAI_ALLOWLIST ?? "").split(";").map((s) => s.trim()).filter(Boolean);
      list.splice(Number(remove.dataset.remove), 1);
      set("DESKAI_ALLOWLIST", list.join(";"), true);
      return true;
    }
    const vaultDelBtn = t.closest<HTMLButtonElement>("[data-vault-delete]");
    if (vaultDelBtn) {
      const name = vaultDelBtn.dataset.vaultDelete!;
      if (confirm(`Delete “${name}” from the Local Vault?`)) {
        state.vaultNotice = null;
        send({ type: "vault_delete_entry", name });
      }
      return true;
    }
    const action = t.closest<HTMLButtonElement>("[data-action]")?.dataset.action;
    if (action === "refresh-vault") {
      requestVault();
      return true;
    }
    if (action === "vault-new-entry") {
      state.vaultEditor = { name: "", username: "", url: "", secret: "" };
      state.vaultNotice = null;
      requestRender();
      (document.getElementById("vault-ed-name") as HTMLInputElement | null)?.focus();
      return true;
    }
    if (action === "vault-ed-cancel") {
      state.vaultEditor = null;
      requestRender();
      return true;
    }
    if (action === "vault-ed-save" && state.vaultEditor) {
      const cleanName = state.vaultEditor.name.trim();
      const cleanSecret = state.vaultEditor.secret;
      if (!cleanName) {
        state.vaultNotice = { ok: false, message: "Please enter an entry name before saving." };
        requestRender();
        return true;
      }
      if (!cleanSecret) {
        state.vaultNotice = { ok: false, message: "Please enter a password or secret value." };
        requestRender();
        return true;
      }
      send({
        type: "vault_save_entry",
        name: cleanName,
        username: state.vaultEditor.username.trim(),
        url: state.vaultEditor.url.trim(),
        secret: cleanSecret,
      });
      state.vaultEditor = null;
      requestRender();
      return true;
    }
    if (action === "add-folder") {
      const input = document.getElementById("new-folder") as HTMLInputElement;
      const path = input.value.trim();
      if (!path) {
        input.focus();
        return true;
      }
      const list = (state.values.DESKAI_ALLOWLIST ?? "").split(";").map((s) => s.trim()).filter(Boolean);
      if (!list.includes(path)) list.push(path);
      set("DESKAI_ALLOWLIST", list.join(";"), true);
      return true;
    }
    return false;
  },

  onKeydown(e) {
    if (e.key === "Enter" && (e.target as HTMLElement).id === "new-folder") {
      (document.querySelector<HTMLButtonElement>('[data-action="add-folder"]'))?.click();
      return true;
    }
    return false;
  },
};
