import { iconSvg, Info } from "../icons";
import { send } from "./bus";
import {
  call,
  CHECK,
  CROSS,
  esc,
  inTauri,
  labelHtml,
  requestRender,
  type SettingsPageModule,
  state,
  type UpdateInfo,
} from "./state";

export function triggerBase64Download(b64: string, filename: string): void {
  const binary = atob(b64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  const blob = new Blob([bytes], { type: filename.endsWith(".json") ? "application/json" : "application/zip" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function checkForUpdates(quiet = false): Promise<void> {
  if (state.updateChecking) return;
  if (!inTauri) {
    if (!quiet) {
      state.updateNotice = { ok: true, message: "Preview mode: updater runs inside the Alpha desktop app." };
      requestRender();
    }
    return;
  }
  state.updateChecking = true;
  if (!quiet) state.updateNotice = null;
  if (state.current === "about") requestRender();
  try {
    const res = await call<UpdateInfo>("updater_check");
    state.updateInfo = res;
    if (res.current_version) state.appVersion = res.current_version;
    state.updateProgress = null;
    if (!quiet) {
      state.updateNotice = res.available && res.version
        ? { ok: true, message: `Alpha v${res.version} is available.` }
        : { ok: true, message: `Alpha v${state.appVersion} is up to date.` };
    }
  } catch (err) {
    if (!quiet) {
      state.updateNotice = { ok: false, message: String(err) };
    }
  } finally {
    state.updateChecking = false;
    if (state.current === "about") requestRender();
  }
}

export async function downloadUpdate(): Promise<void> {
  if (!inTauri || state.updateDownloading || !state.updateInfo?.available) return;
  state.updateDownloading = true;
  state.updateNotice = null;
  state.updateProgress = { downloaded: 0, total: null, percent: 0, stage: "downloading" };
  requestRender();
  try {
    await call("updater_download");
    state.updateProgress = { downloaded: 100, total: 100, percent: 100, stage: "ready" };
    state.updateNotice = { ok: true, message: "Update downloaded. Click Restart to Update to install." };
  } catch (err) {
    state.updateProgress = null;
    state.updateNotice = { ok: false, message: String(err) };
  } finally {
    state.updateDownloading = false;
    if (state.current === "about") requestRender();
  }
}

export async function restartToUpdate(): Promise<void> {
  if (!inTauri || state.updateInstalling) return;
  state.updateInstalling = true;
  state.updateNotice = null;
  requestRender();
  try {
    await call("updater_restart_to_update");
  } catch (err) {
    state.updateInstalling = false;
    state.updateNotice = { ok: false, message: String(err) };
    if (state.current === "about") requestRender();
  }
}

function renderUpdates(): string {
  const versionText = `Alpha v${state.appVersion}`;
  const subText = state.updateChecking
    ? "Checking GitHub Releases…"
    : state.updateInfo?.available && state.updateInfo.version
      ? `Update v${state.updateInfo.version} is available`
      : state.updateInfo && !state.updateInfo.available
        ? "You’re on the latest version."
        : "Check for new signed releases.";
  const checkRow = `<div class="row">${labelHtml(versionText, subText)}<div class="row-control">
    <button class="btn btn-small" type="button" data-action="check-updates" ${state.updateChecking || state.updateDownloading || state.updateInstalling ? "disabled" : ""}>${state.updateChecking ? "Checking…" : "Check for Updates"}</button>
  </div></div>`;

  const notice = state.updateNotice
    ? `<div class="row"><div class="activity-notice" style="flex:1"><span class="badge ${state.updateNotice.ok ? "ok" : "bad"}">${state.updateNotice.ok ? CHECK : CROSS}</span><span>${esc(state.updateNotice.message)}</span></div></div>`
    : "";

  let detailRow = "";
  if (state.updateInfo?.available && state.updateInfo.version) {
    const ready = state.updateProgress?.stage === "ready";
    const pct = state.updateProgress?.percent ?? (ready ? 100 : 0);
    const progText = state.updateProgress?.stage === "installing"
      ? "Shutting down assistant and installing update…"
      : ready
        ? "Download complete. Ready to restart and apply."
        : state.updateDownloading
          ? (state.updateProgress?.percent != null ? `Downloading update… ${state.updateProgress.percent}%` : "Downloading update…")
          : "";
    const progBar = (state.updateDownloading || ready || state.updateInstalling)
      ? `<div class="update-progress-wrap">
          <div class="update-progress-bar"><div class="update-progress-fill" style="width:${pct}%"></div></div>
          <div class="update-progress-meta"><span>${esc(progText)}</span><span>${pct}%</span></div>
        </div>`
      : "";
    const actionBtn = ready
      ? `<button class="btn btn-small btn-primary" type="button" data-action="restart-to-update" ${state.updateInstalling ? "disabled" : ""}>${state.updateInstalling ? "Restarting…" : "Restart to Update"}</button>`
      : `<button class="btn btn-small btn-primary" type="button" data-action="download-update" ${state.updateDownloading ? "disabled" : ""}>${state.updateDownloading ? "Downloading…" : `Download v${esc(state.updateInfo.version)}`}</button>`;

    detailRow = `<div class="row stack">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;width:100%">
        <div class="row-label">
          <span>Version ${esc(state.updateInfo.version)} available</span>
          ${state.updateInfo.date ? `<small>Released ${esc(state.updateInfo.date)}</small>` : ""}
        </div>
        <div class="row-control">${actionBtn}</div>
      </div>
      ${progBar}
      ${state.updateInfo.body ? `<div class="update-notes">${esc(state.updateInfo.body)}</div>` : ""}
    </div>`;
  }

  return `${checkRow}${notice}${detailRow}`;
}

export const aboutPage: SettingsPageModule = {
  page: {
    id: "about",
    title: "About",
    blurb: "Alpha · a voice assistant for your Windows desktop.",
    tint: "#636366",
    icon: iconSvg(Info),
    groups: [
      {
        title: "Updates",
        note: "Signed releases from GitHub Releases (latest.json). Restarting to update gracefully shuts down the Python assistant first.",
        fields: [
          { kind: "toggle", key: "DESKAI_AUTO_UPDATE_CHECK", label: "Check automatically", hint: "Check for new Alpha releases when Settings opens" },
          { kind: "custom", id: "updates" },
        ],
      },
      {
        title: "Diagnostics & Backup",
        note: "Diagnostics zips scrub API keys, Bearer tokens, card numbers, and .env secrets before saving. Backups include workflows, personal memory, schedules, and standing approvals (never API keys).",
        fields: [{ kind: "custom", id: "diagnostics-backup" }],
      },
      {
        title: "Folders",
        fields: [{ kind: "custom", id: "folderlinks" }],
      },
    ],
  },

  renderCustom(id) {
    if (id === "updates") return renderUpdates();
    if (id === "diagnostics-backup") {
      const notice = state.aboutNotice
        ? `<div class="row"><div class="activity-notice" style="flex:1">
            <span class="badge ${state.aboutNotice.ok ? "ok" : "bad"}">${state.aboutNotice.ok ? CHECK : CROSS}</span>
            <span class="about-notice-text">${esc(state.aboutNotice.message)}</span>
            ${state.aboutNotice.downloadB64 && state.aboutNotice.downloadName ? `<button class="btn btn-small" type="button" data-action="download-last-export">Save Copy</button>` : ""}
          </div></div>`
        : "";
      return `<div class="row">
          ${labelHtml("Export Diagnostics", "Scrubbed zip of recent logs, redacted config, and probe results")}
          <div class="row-control">
            <button class="btn btn-small" type="button" data-action="export-diagnostics" ${state.diagBusy || !state.socket ? "disabled" : ""}>${state.diagBusy ? "Exporting…" : "Export Diagnostics"}</button>
          </div>
        </div>
        <div class="row">
          ${labelHtml("Backup & Restore", "Portable zip of workflows, memory, schedules, and standing approvals")}
          <div class="row-control">
            <button class="btn btn-small" type="button" data-action="export-backup" ${state.backupExportBusy || !state.socket ? "disabled" : ""}>${state.backupExportBusy ? "Exporting…" : "Export Backup"}</button>
            <button class="btn btn-small" type="button" data-action="import-backup" ${state.backupImportBusy || !state.socket ? "disabled" : ""}>${state.backupImportBusy ? "Importing…" : "Import Backup"}</button>
            <input type="file" id="backup-file-input" accept=".zip,.json" hidden>
          </div>
        </div>${notice}`;
    }
    if (id === "folderlinks") {
      return [["data", "Logs and data", "Log file, Chrome profile, trash"], ["skills", "Skills and app guides", "What the assistant has learned"], ["env", "Settings file", "The .env this window edits"]]
        .map(([k, name, hint]) => `<div class="row">${labelHtml(name, hint)}<div class="row-control"><button class="btn btn-small" type="button" data-open="${k}">Show in Explorer</button></div></div>`).join("");
    }
    return undefined;
  },

  onClick(t) {
    const action = t.closest<HTMLButtonElement>("[data-action]")?.dataset.action;
    if (action === "export-diagnostics") {
      if (!state.socket || state.diagBusy) return true;
      state.diagBusy = true;
      state.aboutNotice = null;
      send({ type: "export_diagnostics" });
      requestRender();
      return true;
    }
    if (action === "export-backup") {
      if (!state.socket || state.backupExportBusy) return true;
      state.backupExportBusy = true;
      state.aboutNotice = null;
      send({ type: "export_backup" });
      requestRender();
      return true;
    }
    if (action === "import-backup") {
      if (!state.socket || state.backupImportBusy) return true;
      const picker = document.getElementById("backup-file-input") as HTMLInputElement | null;
      if (picker) {
        picker.value = "";
        picker.click();
      }
      return true;
    }
    if (action === "download-last-export") {
      if (state.aboutNotice?.downloadB64 && state.aboutNotice.downloadName) {
        triggerBase64Download(state.aboutNotice.downloadB64, state.aboutNotice.downloadName);
      }
      return true;
    }
    if (action === "check-updates") {
      void checkForUpdates(false);
      return true;
    }
    if (action === "download-update") {
      void downloadUpdate();
      return true;
    }
    if (action === "restart-to-update") {
      void restartToUpdate();
      return true;
    }
    return false;
  },

  onChange(el) {
    if (el.id !== "backup-file-input") return false;
    const file = el.files?.[0];
    if (!file || !state.socket) return true;
    state.backupImportBusy = true;
    state.aboutNotice = null;
    requestRender();
    const reader = new FileReader();
    reader.onload = () => {
      const buf = reader.result as ArrayBuffer;
      const bytes = new Uint8Array(buf);
      let binary = "";
      const chunk = 0x8000;
      for (let i = 0; i < bytes.length; i += chunk) {
        binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
      }
      send({ type: "import_backup", filename: file.name, data_b64: btoa(binary) });
    };
    reader.onerror = () => {
      state.backupImportBusy = false;
      state.aboutNotice = { ok: false, message: "Could not read the selected backup file." };
      requestRender();
    };
    reader.readAsArrayBuffer(file);
    return true;
  },
};
