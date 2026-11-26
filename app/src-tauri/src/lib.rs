//! Alpha overlay shell.
//!
//! One transparent, click-through, never-activating window covers the primary
//! monitor and hosts the island, captions, ghost cursor and edge glow. A normal
//! Settings window edits the `.env` file. This file starts and restarts the
//! Python agent, keeps the overlay out of the way, and owns the tray.

use std::collections::HashMap;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::window::{Effect, EffectsBuilder};
use tauri::{AppHandle, Emitter, LogicalPosition, Manager, PhysicalPosition, WebviewUrl, WebviewWindowBuilder, WindowEvent};
use tauri_plugin_updater::UpdaterExt;

mod hotkeys;
#[cfg(windows)]
mod win;

const APP_ICON: tauri::image::Image<'_> = tauri::include_image!("icons/128x128.png");

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

struct Agent {
    managed: bool, // false when DESKAI_NO_AGENT is set and the agent was started by hand
    token: String,
    port: Mutex<String>,
    child: Mutex<Option<Child>>,
    job_handle: Mutex<Option<isize>>,
}

#[cfg(windows)]
struct OverlayBounds(Mutex<HashMap<String, win::MonitorBounds>>);

#[cfg(windows)]
struct SystemListenerState(Mutex<Option<win::SystemListenerHandle>>);

struct TrayItems {
    command: Mutex<Option<MenuItem<tauri::Wry>>>,
    stop: Mutex<Option<MenuItem<tauri::Wry>>>,
}

struct CommandOpenedAt(Mutex<Option<Instant>>);

struct ChatTiming {
    opened: Mutex<Option<Instant>>,
    closed: Mutex<Option<Instant>>,
    pinned: AtomicBool,
}

#[derive(serde::Deserialize)]
struct ChatAnchor {
    x: i32,
    y: i32,
    edge: String,
}

struct PendingUpdate {
    update: tauri_plugin_updater::Update,
    bytes: Option<Vec<u8>>,
}

struct UpdaterState(tauri::async_runtime::Mutex<Option<PendingUpdate>>);

/// Where the dock's clickable parts are, per overlay window, in physical pixels
/// relative to that window. Everything else in the overlay stays click-through.
#[derive(Clone, Default, serde::Deserialize)]
struct DockRegions {
    /// Cursor here makes the window clickable.
    hit: Vec<[i32; 4]>,
    /// Cursor here only reports its position (for the edge strip and auto-hide).
    near: Vec<[i32; 4]>,
    /// Force the window clickable, used while the dock is being dragged.
    capture: bool,
}

struct DockHit(Mutex<HashMap<String, DockRegions>>);

#[cfg(not(windows))]
#[derive(Clone, Copy, serde::Serialize)]
struct MonitorBounds {
    left: i32,
    top: i32,
    width: i32,
    height: i32,
    primary: bool,
}

#[cfg(not(windows))]
struct OverlayBounds(Mutex<HashMap<String, MonitorBounds>>);

/// Same folder as the agent's DATA_DIR (~/.deskai), which Windows never redirects.
fn data_dir() -> PathBuf {
    std::env::var_os("USERPROFILE")
        .map(PathBuf::from)
        .unwrap_or_else(std::env::temp_dir)
        .join(".deskai")
}

fn agent_dir() -> PathBuf {
    std::env::var_os("DESKAI_AGENT_DIR")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("..").join("agent"))
}

fn root_dir() -> PathBuf {
    let dir = agent_dir().join("..");
    dir.canonicalize().unwrap_or(dir)
}

fn random_token() -> String {
    use std::collections::hash_map::RandomState;
    use std::hash::{BuildHasher, Hasher};
    (0..3)
        .map(|i| {
            let mut h = RandomState::new().build_hasher();
            let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH);
            h.write_u128(now.map(|d| d.as_nanos()).unwrap_or(0) + i);
            h.write_u32(std::process::id());
            format!("{:016x}", h.finish())
        })
        .collect()
}

fn resolve_ws_port() -> String {
    if let Ok(p) = std::env::var("DESKAI_WS_PORT") {
        let trimmed = p.trim();
        if !trimmed.is_empty() {
            return trimmed.to_string();
        }
    }
    if let Ok(text) = std::fs::read_to_string(env_path()) {
        if let Some(p) = parse_env(&text).get("DESKAI_WS_PORT") {
            let trimmed = p.trim();
            if !trimmed.is_empty() {
                return trimmed.to_string();
            }
        }
    }
    "48765".into()
}

fn start_agent_process(token: &str, port: &str) -> (Option<Child>, Option<isize>) {
    let mut cmd = Command::new("uv");
    cmd.args(["run", "--extra", "gpu", "--project"])
        .arg(agent_dir())
        .arg("deskai")
        .env("DESKAI_WS_TOKEN", token)
        .env("DESKAI_WS_PORT", port)
        .env("PYTHONUNBUFFERED", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    match cmd.spawn() {
        Ok(c) => {
            #[cfg(windows)]
            let job = win::kill_with_parent(&c);
            #[cfg(not(windows))]
            let job = None;
            (Some(c), job)
        }
        Err(e) => {
            eprintln!("could not start agent: {e}");
            (None, None)
        }
    }
}

fn spawn_agent() -> Agent {
    let managed = std::env::var_os("DESKAI_NO_AGENT").is_none();
    let token = random_token();
    let port = resolve_ws_port();
    let (child, job) = if managed { start_agent_process(&token, &port) } else { (None, None) };
    Agent {
        managed,
        token,
        port: Mutex::new(port),
        child: Mutex::new(child),
        job_handle: Mutex::new(job),
    }
}

#[tauri::command]
fn overlay_bounds(
    window: tauri::WebviewWindow,
    bounds: tauri::State<OverlayBounds>,
) -> Option<serde_json::Value> {
    let map = bounds.0.lock().ok()?;
    let b = map.get(window.label())?;
    serde_json::to_value(b).ok()
}

/// Which monitor this overlay window sits on: 0 is the primary, then the others
/// in the order Deskai lists them (left to right).
#[tauri::command]
fn overlay_index(window: tauri::WebviewWindow) -> usize {
    window
        .label()
        .strip_prefix("overlay-")
        .and_then(|n| n.parse().ok())
        .unwrap_or(0)
}

#[derive(serde::Serialize)]
struct MonitorInfo {
    index: usize,
    primary: bool,
    left: i32,
    top: i32,
    width: i32,
    height: i32,
}

/// True while the launch animation plays; the dock poll then turns Escape into "intro-skip".
static INTRO_ACTIVE: AtomicBool = AtomicBool::new(false);

#[tauri::command]
fn intro_active(on: bool) {
    INTRO_ACTIVE.store(on, Ordering::SeqCst);
}

#[tauri::command]
fn monitors_list() -> Vec<MonitorInfo> {
    #[cfg(windows)]
    {
        win::list_monitors()
            .into_iter()
            .enumerate()
            .map(|(index, m)| MonitorInfo { index, primary: m.primary, left: m.left, top: m.top, width: m.width, height: m.height })
            .collect()
    }
    #[cfg(not(windows))]
    {
        Vec::new()
    }
}

#[tauri::command]
fn dock_regions(window: tauri::WebviewWindow, regions: DockRegions, state: tauri::State<DockHit>) {
    if let Ok(mut map) = state.0.lock() {
        if regions.hit.is_empty() && regions.near.is_empty() && !regions.capture {
            map.remove(window.label());
        } else {
            map.insert(window.label().to_string(), regions);
        }
    }
}

fn dock_state_path() -> PathBuf {
    data_dir().join("dock.json")
}

#[tauri::command]
fn dock_state_load() -> Option<serde_json::Value> {
    let raw = std::fs::read_to_string(dock_state_path()).ok()?;
    serde_json::from_str(&raw).ok()
}

#[tauri::command]
fn dock_state_save(state: serde_json::Value) -> Result<(), String> {
    let edge = state.get("edge").and_then(|v| v.as_str()).unwrap_or("");
    let along = state.get("along").and_then(|v| v.as_f64()).unwrap_or(-1.0);
    if !["left", "right", "top", "bottom"].contains(&edge) || !(0.0..=1.0).contains(&along) {
        return Err("invalid dock state".into());
    }
    let dir = data_dir();
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let clean = serde_json::json!({ "edge": edge, "along": along });
    std::fs::write(dock_state_path(), clean.to_string()).map_err(|e| e.to_string())
}

#[tauri::command]
fn dock_reset(app: AppHandle) {
    let _ = std::fs::remove_file(dock_state_path());
    let _ = app.emit("dock-reset", ());
}

#[tauri::command]
async fn show_settings(app: AppHandle) {
    open_settings(&app);
}

/// The agent's WebSocket URL: ours if we started it, otherwise whatever a
/// separately started agent wrote to ws.json.
#[tauri::command]
fn ws_url(agent: tauri::State<Agent>) -> Option<String> {
    if agent.managed {
        let port = agent.port.lock().ok()?.clone();
        return Some(format!("ws://127.0.0.1:{}/?token={}", port, agent.token));
    }
    let raw = std::fs::read_to_string(data_dir().join("ws.json")).ok()?;
    let v: serde_json::Value = serde_json::from_str(&raw).ok()?;
    v.get("url")?.as_str().map(str::to_owned)
}

/// Gracefully stop the managed Python agent sidecar (and its child tree).
fn stop_agent_sync(agent: &Agent) -> Result<(), String> {
    if !agent.managed {
        return Ok(());
    }
    let mut slot = agent.child.lock().map_err(|e| e.to_string())?;
    #[cfg(windows)]
    if let Ok(mut job_slot) = agent.job_handle.lock() {
        if let Some(raw_job) = job_slot.take() {
            win::close_job_handle(raw_job);
        }
    }
    if let Some(mut child) = slot.take() {
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            let mut kill = Command::new("taskkill");
            kill.args(["/T", "/F", "/PID", &child.id().to_string()]);
            kill.creation_flags(CREATE_NO_WINDOW);
            let _ = kill.status();
        }
        #[cfg(not(windows))]
        {
            let _ = child.kill();
        }
        let _ = child.wait();
    }
    Ok(())
}

/// Stop the agent (and the python under uv) and start it again with the same
/// token, so open windows reconnect on their own.
fn restart_agent_sync(agent: &Agent) -> Result<(), String> {
    if !agent.managed {
        return Err("The assistant was started by hand; restart it there.".into());
    }
    stop_agent_sync(agent)?;
    let mut slot = agent.child.lock().map_err(|e| e.to_string())?;
    let port = resolve_ws_port();
    if let Ok(mut guard) = agent.port.lock() {
        *guard = port.clone();
    }
    let (next_child, next_job) = start_agent_process(&agent.token, &port);
    *slot = next_child;
    if let Ok(mut job_slot) = agent.job_handle.lock() {
        *job_slot = next_job;
    }
    if slot.is_some() {
        Ok(())
    } else {
        Err("Could not start the assistant. Is uv installed?".into())
    }
}

#[tauri::command]
async fn agent_restart(app: AppHandle) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || restart_agent_sync(&app.state::<Agent>()))
        .await
        .map_err(|e| e.to_string())?
}

// ---------------------------------------------------------------- auto-updater

#[derive(serde::Serialize)]
struct UpdateInfo {
    available: bool,
    current_version: String,
    version: Option<String>,
    date: Option<String>,
    body: Option<String>,
}

#[derive(Clone, serde::Serialize)]
struct UpdateProgressPayload {
    downloaded: u64,
    total: Option<u64>,
    percent: Option<u8>,
    stage: String,
}

#[tauri::command]
fn app_version() -> String {
    env!("CARGO_PKG_VERSION").to_string()
}

#[tauri::command]
async fn updater_check(app: AppHandle) -> Result<UpdateInfo, String> {
    let current_version = env!("CARGO_PKG_VERSION").to_string();
    let updater = app.updater().map_err(|e| format!("Updater unavailable: {e}"))?;
    let found = updater.check().await.map_err(|e| format!("Could not check for updates: {e}"))?;
    let state = app.state::<UpdaterState>();
    let mut guard = state.0.lock().await;
    if let Some(update) = found {
        let info = UpdateInfo {
            available: true,
            current_version,
            version: Some(update.version.clone()),
            date: update.date.map(|d| d.to_string()),
            body: update.body.clone(),
        };
        *guard = Some(PendingUpdate { update, bytes: None });
        Ok(info)
    } else {
        *guard = None;
        Ok(UpdateInfo {
            available: false,
            current_version,
            version: None,
            date: None,
            body: None,
        })
    }
}

#[tauri::command]
async fn updater_download(app: AppHandle) -> Result<(), String> {
    let state = app.state::<UpdaterState>();
    let mut guard = state.0.lock().await;
    let pending = guard
        .as_mut()
        .ok_or_else(|| "No pending update. Check for updates first.".to_string())?;

    let app_prog = app.clone();
    let downloaded_acc = std::sync::Arc::new(std::sync::atomic::AtomicU64::new(0));
    let acc_chunk = downloaded_acc.clone();
    let app_done = app.clone();

    let bytes = pending
        .update
        .download(
            move |chunk_len, content_len| {
                let done = acc_chunk.fetch_add(chunk_len as u64, std::sync::atomic::Ordering::Relaxed)
                    + chunk_len as u64;
                let pct = content_len.and_then(|tot| {
                    if tot > 0 {
                        Some(((done.saturating_mul(100)) / tot).min(100) as u8)
                    } else {
                        None
                    }
                });
                let _ = app_prog.emit_to(
                    "settings",
                    "updater-progress",
                    UpdateProgressPayload {
                        downloaded: done,
                        total: content_len,
                        percent: pct,
                        stage: "downloading".into(),
                    },
                );
            },
            move || {
                let total = downloaded_acc.load(std::sync::atomic::Ordering::Relaxed);
                let _ = app_done.emit_to(
                    "settings",
                    "updater-progress",
                    UpdateProgressPayload {
                        downloaded: total,
                        total: Some(total),
                        percent: Some(100),
                        stage: "ready".into(),
                    },
                );
            },
        )
        .await
        .map_err(|e| format!("Update download failed: {e}"))?;

    pending.bytes = Some(bytes);
    Ok(())
}

#[tauri::command]
async fn updater_restart_to_update(app: AppHandle) -> Result<(), String> {
    let state = app.state::<UpdaterState>();
    let mut guard = state.0.lock().await;
    let pending = guard
        .take()
        .ok_or_else(|| "No downloaded update ready to install.".to_string())?;
    let bytes = pending
        .bytes
        .ok_or_else(|| "Update has not been downloaded yet.".to_string())?;

    let _ = app.emit_to(
        "settings",
        "updater-progress",
        UpdateProgressPayload {
            downloaded: bytes.len() as u64,
            total: Some(bytes.len() as u64),
            percent: Some(100),
            stage: "installing".into(),
        },
    );

    // Gracefully shut down the Python agent sidecar before installing and restarting.
    let app_stop = app.clone();
    tauri::async_runtime::spawn_blocking(move || stop_agent_sync(&app_stop.state::<Agent>()))
        .await
        .map_err(|e| e.to_string())??;

    pending
        .update
        .install(bytes)
        .map_err(|e| format!("Could not install update: {e}"))?;

    app.restart();
}

// ---------------------------------------------------------------- .env editing

fn env_path() -> PathBuf {
    root_dir().join(".env")
}

fn parse_env(text: &str) -> HashMap<String, String> {
    let mut map = HashMap::new();
    for line in text.lines() {
        let line = line.trim();
        if line.starts_with('#') || !line.contains('=') {
            continue;
        }
        let (k, v) = line.split_once('=').unwrap();
        let mut v = v.trim().to_string();
        if v.len() >= 2 && v.starts_with('"') && v.ends_with('"') {
            v = v[1..v.len() - 1].replace("\\\"", "\"").replace("\\\\", "\\");
        }
        map.insert(k.trim().to_string(), v);
    }
    map
}

fn quote(v: &str) -> String {
    let needs = v.contains('#') || v.contains('"') || v.starts_with(' ') || v.ends_with(' ');
    if needs {
        format!("\"{}\"", v.replace('\\', "\\\\").replace('"', "\\\""))
    } else {
        v.to_string()
    }
}

fn valid_env_key(k: &str) -> bool {
    !k.is_empty() && k.bytes().all(|b| b.is_ascii_uppercase() || b.is_ascii_digit() || b == b'_')
}

fn load_effective_env() -> HashMap<String, String> {
    let example = std::fs::read_to_string(root_dir().join(".env.example")).unwrap_or_default();
    let mut values = parse_env(&example);
    if let Ok(current) = std::fs::read_to_string(env_path()) {
        values.extend(parse_env(&current));
    }
    values
}

fn configured_hotkeys(values: &HashMap<String, String>) -> (String, String) {
    let cmd = values
        .get("DESKAI_COMMAND_HOTKEY")
        .cloned()
        .unwrap_or_else(|| hotkeys::DEFAULT_COMMAND_HOTKEY.to_string());
    let panic = values
        .get("DESKAI_PANIC_HOTKEY")
        .cloned()
        .unwrap_or_else(|| hotkeys::DEFAULT_PANIC_HOTKEY.to_string());
    (cmd, panic)
}

fn format_command_menu_label(canonical: &str) -> String {
    if canonical.is_empty() {
        "Type a command…".to_string()
    } else {
        format!("Type a command… ({canonical})")
    }
}

fn format_stop_menu_label(canonical: &str) -> String {
    if canonical.is_empty() {
        "Stop (Esc Esc)".to_string()
    } else {
        format!("Stop ({canonical} / Esc Esc)")
    }
}

fn update_tray_hotkey_labels(app: &AppHandle, status: &hotkeys::HotkeyStatus) {
    let tray = app.state::<TrayItems>();
    if let Ok(guard) = tray.command.lock() {
        if let Some(item) = guard.as_ref() {
            let label = if status.command.active {
                format_command_menu_label(&status.command.configured)
            } else {
                format_command_menu_label("")
            };
            let _ = item.set_text(label);
        }
    }
    if let Ok(guard) = tray.stop.lock() {
        if let Some(item) = guard.as_ref() {
            let label = if status.panic.active {
                format_stop_menu_label(&status.panic.configured)
            } else {
                format_stop_menu_label("")
            };
            let _ = item.set_text(label);
        }
    };
}

fn current_hotkey_status(app: &AppHandle) -> hotkeys::HotkeyStatus {
    #[cfg(windows)]
    {
        if let Ok(guard) = app.state::<SystemListenerState>().0.lock() {
            if let Some(handle) = guard.as_ref() {
                return handle.status();
            }
        }
    }
    let _ = app;
    hotkeys::HotkeyStatus::default()
}

#[tauri::command]
fn hotkeys_status(app: AppHandle) -> hotkeys::HotkeyStatus {
    current_hotkey_status(&app)
}

#[tauri::command]
fn settings_load() -> Result<serde_json::Value, String> {
    let example = std::fs::read_to_string(root_dir().join(".env.example")).unwrap_or_default();
    let mut values = parse_env(&example);
    let exists = env_path().exists();
    if exists {
        let current = std::fs::read_to_string(env_path()).map_err(|e| e.to_string())?;
        values.extend(parse_env(&current));
    }
    values
        .entry("DESKAI_COMMAND_HOTKEY".into())
        .or_insert_with(|| hotkeys::DEFAULT_COMMAND_HOTKEY.to_string());
    values
        .entry("DESKAI_PANIC_HOTKEY".into())
        .or_insert_with(|| hotkeys::DEFAULT_PANIC_HOTKEY.to_string());
    Ok(serde_json::json!({ "values": values, "path": env_path(), "exists": exists }))
}

/// Update the given keys in .env, keeping comments and order; new keys are appended.
/// If hotkey keys are included, validates and re-registers them live via RegisterHotKey
/// without requiring a restart (rolling back and returning a clear error on conflict).
#[tauri::command]
fn settings_save(
    app: AppHandle,
    mut values: HashMap<String, String>,
) -> Result<hotkeys::HotkeyStatus, String> {
    for (k, v) in &values {
        if !valid_env_key(k) {
            return Err(format!("Invalid setting key: {k}"));
        }
        if v.contains('\n') || v.contains('\r') {
            return Err(format!("Setting {k} cannot contain newlines."));
        }
    }

    let hotkeys_touched = values.contains_key("DESKAI_COMMAND_HOTKEY")
        || values.contains_key("DESKAI_PANIC_HOTKEY");

    let mut live_status = current_hotkey_status(&app);
    let mut prev_hotkeys: Option<(Option<hotkeys::HotkeySpec>, Option<hotkeys::HotkeySpec>)> = None;
    if hotkeys_touched {
        let prev_env = load_effective_env();
        let (prev_cmd_raw, prev_panic_raw) = configured_hotkeys(&prev_env);
        prev_hotkeys = hotkeys::parse_hotkey_pair(&prev_cmd_raw, &prev_panic_raw).ok();

        let mut merged = prev_env;
        merged.extend(values.clone());
        let (cmd_raw, panic_raw) = configured_hotkeys(&merged);
        let (cmd_spec, panic_spec) = hotkeys::parse_hotkey_pair(&cmd_raw, &panic_raw)?;

        if values.contains_key("DESKAI_COMMAND_HOTKEY") {
            values.insert(
                "DESKAI_COMMAND_HOTKEY".into(),
                cmd_spec
                    .as_ref()
                    .map(|s| s.canonical.clone())
                    .unwrap_or_default(),
            );
        }
        if values.contains_key("DESKAI_PANIC_HOTKEY") {
            values.insert(
                "DESKAI_PANIC_HOTKEY".into(),
                panic_spec
                    .as_ref()
                    .map(|s| s.canonical.clone())
                    .unwrap_or_default(),
            );
        }

        #[cfg(windows)]
        {
            let listener_state = app.state::<SystemListenerState>();
            let guard = listener_state.0.lock().map_err(|e| e.to_string())?;
            if let Some(handle) = guard.as_ref() {
                live_status = handle.apply_hotkeys(cmd_spec, panic_spec, true)?;
                update_tray_hotkey_labels(&app, &live_status);
            }
        }
    }

    let base = std::fs::read_to_string(env_path())
        .or_else(|_| std::fs::read_to_string(root_dir().join(".env.example")))
        .unwrap_or_default();
    let mut pending = values.clone();
    let mut out: Vec<String> = base
        .lines()
        .map(|line| {
            let trimmed = line.trim_start();
            if !trimmed.starts_with('#') {
                if let Some((k, _)) = trimmed.split_once('=') {
                    if let Some(v) = pending.remove(k.trim()) {
                        return format!("{}={}", k.trim(), quote(&v));
                    }
                }
            }
            line.to_string()
        })
        .collect();
    let mut rest: Vec<_> = pending.into_iter().collect();
    rest.sort();
    for (k, v) in rest {
        out.push(format!("{}={}", k, quote(&v)));
    }
    let tmp_path = env_path().with_extension("env.tmp");
    let write_res = std::fs::write(&tmp_path, out.join("\n") + "\n")
        .and_then(|_| std::fs::rename(&tmp_path, env_path()));
    if let Err(e) = write_res {
        let _ = std::fs::remove_file(&tmp_path);
        #[cfg(windows)]
        if hotkeys_touched {
            if let Some((old_cmd, old_panic)) = prev_hotkeys {
                if let Ok(guard) = app.state::<SystemListenerState>().0.lock() {
                    if let Some(handle) = guard.as_ref() {
                        if let Ok(restored) = handle.apply_hotkeys(old_cmd, old_panic, false) {
                            update_tray_hotkey_labels(&app, &restored);
                        }
                    }
                }
            }
        }
        return Err(e.to_string());
    }
    let ui: HashMap<&String, &String> = values
        .iter()
        .filter(|(k, _)| {
            k.starts_with("DESKAI_UI_")
                || k.starts_with("DESKAI_DOCK_")
                || k.starts_with("DESKAI_MASCOT_")
        })
        .collect();
    if let Some(theme) = values.get("DESKAI_UI_THEME") {
        let glass = theme.trim().eq_ignore_ascii_case("liquid-glass");
        for label in ["settings", "chat", "command"] {
            if let Some(w) = app.get_webview_window(label) {
                apply_window_backdrop(&w, glass);
            }
        }
    }
    if !ui.is_empty() {
        let _ = app.emit("ui-settings-changed", ui);
    }
    Ok(live_status)
}

#[tauri::command]
fn open_folder(which: String) -> Result<(), String> {
    let path = match which.as_str() {
        "data" => data_dir(),
        "skills" => agent_dir(),
        "env" => root_dir(),
        "extension" => root_dir().join("extension"),
        _ => return Err("unknown folder".into()),
    };
    Command::new("explorer").arg(path).spawn().map(|_| ()).map_err(|e| e.to_string())
}

#[tauri::command]
fn hide_command(app: AppHandle) {
    if let Some(w) = app.get_webview_window("command") {
        let _ = w.hide();
    }
}

// ---------------------------------------------------------------- windows

fn command_position(app: &AppHandle, width: f64) -> Option<(f64, f64)> {
    let mon = app.primary_monitor().ok()??;
    let scale = mon.scale_factor().max(1.0);
    let mon_w = mon.size().width as f64 / scale;
    let mon_h = mon.size().height as f64 / scale;
    let mon_x = mon.position().x as f64 / scale;
    let mon_y = mon.position().y as f64 / scale;
    let x = mon_x + (mon_w - width) / 2.0;
    let y = mon_y + (mon_h * 0.24).max(96.0);
    Some((x, y))
}

fn mark_command_opened(app: &AppHandle) {
    if let Ok(mut slot) = app.state::<CommandOpenedAt>().0.lock() {
        *slot = Some(Instant::now());
    }
}

fn command_in_open_grace(app: &AppHandle) -> bool {
    app.state::<CommandOpenedAt>()
        .0
        .lock()
        .ok()
        .and_then(|slot| *slot)
        .map(|t| t.elapsed() < Duration::from_millis(250))
        .unwrap_or(false)
}

fn is_glass_theme() -> bool {
    load_effective_env()
        .get("DESKAI_UI_THEME")
        .map(|v| v.trim().eq_ignore_ascii_case("liquid-glass"))
        .unwrap_or(false)
}

fn apply_window_backdrop(w: &tauri::WebviewWindow, glass: bool) {
    if glass {
        let _ = w.set_effects(Some(
            EffectsBuilder::new()
                .effect(Effect::Acrylic)
                .build(),
        ));
    } else {
        let _ = w.set_effects(None);
    }
    #[cfg(windows)]
    if let Ok(raw) = w.hwnd() {
        win::set_system_backdrop_acrylic(raw.0 as isize, glass);
        if w.label() == "chat" || w.label() == "command" {
            win::set_rounded_corners(raw.0 as isize, glass);
        }
    }
}

fn open_command(app: &AppHandle, toggle: bool) {
    const W: f64 = 520.0;
    const H: f64 = 64.0;
    let glass = is_glass_theme();
    if let Some(w) = app.get_webview_window("command") {
        if toggle && w.is_visible().unwrap_or(false) {
            let _ = w.hide();
            return;
        }
        mark_command_opened(app);
        apply_window_backdrop(&w, glass);
        if let Some((x, y)) = command_position(app, W) {
            let _ = w.set_position(LogicalPosition::new(x, y));
        }
        let _ = w.show();
        #[cfg(windows)]
        if let Ok(raw) = w.hwnd() {
            win::focus_command_window(raw.0 as isize);
        }
        let _ = w.set_focus();
        let _ = w.emit("command-open", ());
        return;
    }
    mark_command_opened(app);
    let mut builder = WebviewWindowBuilder::new(app, "command", WebviewUrl::App("command.html".into()))
        .title("Alpha Command")
        .inner_size(W, H)
        .transparent(true)
        .decorations(false)
        .always_on_top(true)
        .skip_taskbar(true)
        .resizable(false)
        .shadow(false)
        .focused(true);
    if glass {
        builder = builder.effects(EffectsBuilder::new().effect(Effect::Acrylic).build());
    }
    if let Some((x, y)) = command_position(app, W) {
        builder = builder.position(x, y);
    } else {
        builder = builder.center();
    }
    match builder.build() {
        Ok(w) => {
            let w_blur = w.clone();
            let app_blur = app.clone();
            w.on_window_event(move |event| {
                if let WindowEvent::Focused(false) = event {
                    if !command_in_open_grace(&app_blur) {
                        let _ = w_blur.hide();
                    }
                }
            });
            #[cfg(windows)]
            if let Ok(raw) = w.hwnd() {
                win::set_rounded_corners(raw.0 as isize, glass);
                win::focus_command_window(raw.0 as isize);
            }
            let _ = w.set_focus();
            let _ = w.emit("command-open", ());
        }
        Err(e) => eprintln!("could not open command bar: {e}"),
    }
}

fn emit_chat_visibility(app: &AppHandle, open: bool) {
    for (label, w) in app.webview_windows() {
        if label.starts_with("overlay") {
            let _ = w.emit("chat-visibility", serde_json::json!({ "open": open }));
        }
    }
}

fn mark_chat_opened(app: &AppHandle) {
    if let Ok(mut slot) = app.state::<ChatTiming>().opened.lock() {
        *slot = Some(Instant::now());
    }
}

fn mark_chat_closed(app: &AppHandle) {
    if let Ok(mut slot) = app.state::<ChatTiming>().closed.lock() {
        *slot = Some(Instant::now());
    }
}

fn chat_in_open_grace(app: &AppHandle) -> bool {
    app.state::<ChatTiming>()
        .opened
        .lock()
        .ok()
        .and_then(|slot| *slot)
        .map(|t| t.elapsed() < Duration::from_millis(280))
        .unwrap_or(false)
}

fn chat_just_closed(app: &AppHandle) -> bool {
    app.state::<ChatTiming>()
        .closed
        .lock()
        .ok()
        .and_then(|slot| *slot)
        .map(|t| t.elapsed() < Duration::from_millis(220))
        .unwrap_or(false)
}

fn is_chat_pinned(app: &AppHandle) -> bool {
    app.state::<ChatTiming>().pinned.load(Ordering::SeqCst)
}

#[tauri::command]
fn set_chat_pinned(app: AppHandle, pinned: bool) {
    app.state::<ChatTiming>().pinned.store(pinned, Ordering::SeqCst);
}

#[tauri::command]
fn start_chat_drag(window: tauri::WebviewWindow) {
    let _ = window.start_dragging();
}

#[tauri::command]
async fn hide_chat(app: AppHandle) {
    app.state::<ChatTiming>().pinned.store(false, Ordering::SeqCst);
    if let Some(w) = app.get_webview_window("chat") {
        let _ = w.hide();
    }
    mark_chat_closed(&app);
    emit_chat_visibility(&app, false);
}

#[tauri::command]
async fn toggle_chat(app: AppHandle, anchor: ChatAnchor) {
    const W: f64 = 344.0;
    const H: f64 = 436.0;
    let glass = is_glass_theme();
    if let Some(w) = app.get_webview_window("chat") {
        if w.is_visible().unwrap_or(false) {
            let _ = w.hide();
            mark_chat_closed(&app);
            emit_chat_visibility(&app, false);
            return;
        }
        if chat_just_closed(&app) {
            return;
        }
        mark_chat_opened(&app);
        apply_window_backdrop(&w, glass);
        let _ = w.set_position(PhysicalPosition::new(anchor.x, anchor.y));
        let _ = w.show();
        #[cfg(windows)]
        if let Ok(raw) = w.hwnd() {
            win::focus_command_window(raw.0 as isize);
        }
        let _ = w.set_focus();
        let _ = w.emit("chat-open", serde_json::json!({ "edge": anchor.edge }));
        emit_chat_visibility(&app, true);
        return;
    }
    if chat_just_closed(&app) {
        return;
    }
    mark_chat_opened(&app);
    let mut builder = WebviewWindowBuilder::new(&app, "chat", WebviewUrl::App("chat.html".into()))
        .title("Alpha Chat")
        .inner_size(W, H)
        .transparent(true)
        .decorations(false)
        .always_on_top(true)
        .skip_taskbar(true)
        .resizable(false)
        .shadow(false)
        .visible(false)
        .focused(true);
    if glass {
        builder = builder.effects(EffectsBuilder::new().effect(Effect::Acrylic).build());
    }
    match builder.build() {
        Ok(w) => {
            let _ = w.set_position(PhysicalPosition::new(anchor.x, anchor.y));
            let w_blur = w.clone();
            let app_blur = app.clone();
            w.on_window_event(move |event| {
                if let WindowEvent::Focused(false) = event {
                    if !chat_in_open_grace(&app_blur) && !is_chat_pinned(&app_blur) {
                        let _ = w_blur.hide();
                        mark_chat_closed(&app_blur);
                        emit_chat_visibility(&app_blur, false);
                    }
                }
            });
            #[cfg(windows)]
            if let Ok(raw) = w.hwnd() {
                win::set_system_backdrop_acrylic(raw.0 as isize, glass);
                win::set_rounded_corners(raw.0 as isize, glass);
            }
            let _ = w.show();
            #[cfg(windows)]
            if let Ok(raw) = w.hwnd() {
                win::focus_command_window(raw.0 as isize);
            }
            let _ = w.set_focus();
            emit_chat_visibility(&app, true);
        }
        Err(e) => eprintln!("could not open chat window: {e}"),
    }
}

#[tauri::command]
fn set_window_glass(app: AppHandle, enabled: bool) {
    for label in ["settings", "chat", "command"] {
        if let Some(w) = app.get_webview_window(label) {
            apply_window_backdrop(&w, enabled);
        }
    }
}

fn open_settings(app: &AppHandle) {
    let glass = is_glass_theme();
    if let Some(w) = app.get_webview_window("settings") {
        apply_window_backdrop(&w, glass);
        let _ = w.unminimize();
        let _ = w.show();
        let _ = w.set_focus();
        return;
    }
    let mut builder = WebviewWindowBuilder::new(app, "settings", WebviewUrl::App("settings.html".into()))
        .title("Alpha Settings")
        .icon(APP_ICON.clone())
        .expect("settings icon")
        .transparent(true)
        .inner_size(880.0, 640.0)
        .min_inner_size(740.0, 520.0)
        .center();
    if glass {
        builder = builder.effects(
            EffectsBuilder::new()
                .effect(Effect::Acrylic)
                .build(),
        );
    }
    if let Err(e) = builder.build() {
        eprintln!("could not open settings: {e}");
    }
}

#[cfg(windows)]
fn attach_overlay_dpi_guard(app: &AppHandle, window: &tauri::WebviewWindow) {
    let label = window.label().to_string();
    let app_handle = app.clone();
    let win_clone = window.clone();
    window.on_window_event(move |event| {
        if matches!(event, WindowEvent::ScaleFactorChanged { .. }) {
            let bounds = app_handle
                .state::<OverlayBounds>()
                .0
                .lock()
                .ok()
                .and_then(|map| map.get(&label).copied());
            if let Some(b) = bounds {
                win::fit_overlay_window(&win_clone, b);
            }
        }
    });
}

#[cfg(windows)]
fn sync_monitor_overlays(app: &AppHandle) {
    let monitors = win::list_monitors();
    let existing_map = app
        .state::<OverlayBounds>()
        .0
        .lock()
        .map(|m| m.clone())
        .unwrap_or_default();
    let open_secondary_labels: Vec<String> = app
        .webview_windows()
        .keys()
        .filter(|k| k.starts_with("overlay-"))
        .cloned()
        .collect();
    let plan = win::plan_overlay_reconciliation(
        &existing_map,
        &open_secondary_labels,
        &monitors,
        win::primary_bounds(),
    );

    if let Ok(mut map) = app.state::<OverlayBounds>().0.lock() {
        map.insert("overlay".into(), plan.primary);
    }
    if let Some(overlay) = app.get_webview_window("overlay") {
        let drifted = overlay
            .hwnd()
            .map(|h| win::needs_refit(h.0 as isize, plan.primary))
            .unwrap_or(true);
        if plan.primary_changed || drifted {
            win::fit_overlay_window(&overlay, plan.primary);
        } else {
            let _ = overlay.emit("overlay-bounds-changed", plan.primary);
        }
    }

    for (label, mon, changed) in plan.secondaries {
        if let Ok(mut map) = app.state::<OverlayBounds>().0.lock() {
            map.insert(label.clone(), mon);
        }

        if let Some(existing) = app.get_webview_window(&label) {
            let drifted = existing
                .hwnd()
                .map(|h| win::needs_refit(h.0 as isize, mon))
                .unwrap_or(true);
            if changed || drifted {
                win::fit_overlay_window(&existing, mon);
            }
            continue;
        }

        let scale = (mon.dpi.max(96) as f64) / 96.0;
        let built = WebviewWindowBuilder::new(
            app,
            &label,
            WebviewUrl::App("index.html?role=monitor".into()),
        )
        .title("Alpha")
        .transparent(true)
        .decorations(false)
        .always_on_top(true)
        .skip_taskbar(true)
        .focused(false)
        .visible(false)
        .shadow(false)
        .resizable(false)
        .position(mon.left as f64 / scale, mon.top as f64 / scale)
        .inner_size(mon.width as f64 / scale, (mon.height - 1).max(1) as f64 / scale)
        .build();
        match built {
            Ok(win_view) => {
                attach_overlay_dpi_guard(app, &win_view);
                win::fit_overlay_window(&win_view, mon);
            }
            Err(e) => eprintln!("could not create secondary overlay {label}: {e}"),
        }
    }

    // Close and clean up any overlays for unplugged monitors.
    if !plan.to_close.is_empty() {
        if let Ok(mut map) = app.state::<OverlayBounds>().0.lock() {
            for k in &plan.to_close {
                map.remove(k);
            }
        }
        for k in plan.to_close {
            if let Some(w) = app.get_webview_window(&k) {
                let _ = w.close();
            }
        }
    }
}

/// Overlay windows are click-through. While the cursor is over a part of the dock,
/// switch that one window to clickable, and back again when it leaves. The same
/// loop reports how close the cursor is, so the dock can peek out of its edge.
#[cfg(windows)]
fn start_dock_poll(app: AppHandle) {
    std::thread::spawn(move || {
        let mut ignoring: HashMap<String, bool> = HashMap::new();
        let mut seen: HashMap<String, (i32, i32)> = HashMap::new();
        let mut ticks: u32 = 0;
        loop {
            std::thread::sleep(Duration::from_millis(16));
            ticks = ticks.wrapping_add(1);
            if ticks.is_multiple_of(120) {
                ignoring.clear(); // display changes reset click-through; re-assert now and then
            }
            if ticks.is_multiple_of(60) {
                let h_top = app.clone();
                let _ = app.run_on_main_thread(move || {
                    for (label, w) in h_top.webview_windows() {
                        if label.starts_with("overlay") {
                            if let Ok(h) = w.hwnd() {
                                win::raise_topmost(h.0 as isize);
                            }
                        }
                    }
                });
            }
            if INTRO_ACTIVE.load(Ordering::SeqCst) && win::escape_down() {
                INTRO_ACTIVE.store(false, Ordering::SeqCst);
                let _ = app.emit("intro-skip", ());
            }
            let Some((cx, cy)) = win::cursor_pos() else { continue };
            let regions = match app.state::<DockHit>().0.lock() {
                Ok(m) => m.clone(),
                Err(_) => continue,
            };
            let bounds = match app.state::<OverlayBounds>().0.lock() {
                Ok(m) => m.clone(),
                Err(_) => continue,
            };
            for label in ignoring.keys().cloned().collect::<Vec<_>>() {
                if !regions.contains_key(&label) {
                    let h_ct = app.clone();
                    let lbl = label.clone();
                    let _ = app.run_on_main_thread(move || {
                        if let Some(w) = h_ct.get_webview_window(&lbl) {
                            if let Ok(h) = w.hwnd() {
                                win::set_click_through(h.0 as isize, true);
                            }
                        }
                    });
                    ignoring.remove(&label);
                    seen.remove(&label);
                }
            }
            for (label, r) in regions {
                let Some(b) = bounds.get(&label) else { continue };
                let (lx, ly) = (cx - b.left, cy - b.top);
                let inside = |rects: &[[i32; 4]]| {
                    rects.iter().any(|q| lx >= q[0] && lx < q[2] && ly >= q[1] && ly < q[3])
                };
                let hit = r.capture || inside(&r.hit);
                let want_ignore = !hit;
                if ignoring.get(&label) != Some(&want_ignore) {
                    let h_ct = app.clone();
                    let lbl = label.clone();
                    let _ = app.run_on_main_thread(move || {
                        if let Some(w) = h_ct.get_webview_window(&lbl) {
                            if let Ok(h) = w.hwnd() {
                                win::set_click_through(h.0 as isize, want_ignore);
                            }
                        }
                    });
                    ignoring.insert(label.clone(), want_ignore);
                }
                let pos = if hit || inside(&r.near) { (lx, ly) } else { (-1, -1) };
                if seen.get(&label) != Some(&pos) {
                    seen.insert(label.clone(), pos);
                    let _ = app.emit_to(label.as_str(), "dock-cursor", serde_json::json!({ "x": pos.0, "y": pos.1 }));
                }
            }
        }
    });
}

fn needs_setup() -> bool {
    let text = std::fs::read_to_string(env_path()).unwrap_or_default();
    parse_env(&text).get("DESKAI_API_KEY").map(|k| k.is_empty()).unwrap_or(true)
}

pub fn run() {
    let mut builder = tauri::Builder::default()
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(spawn_agent())
        .manage(OverlayBounds(Mutex::new(HashMap::new())))
        .manage(TrayItems {
            command: Mutex::new(None),
            stop: Mutex::new(None),
        })
        .manage(CommandOpenedAt(Mutex::new(None)))
        .manage(ChatTiming {
            opened: Mutex::new(None),
            closed: Mutex::new(None),
            pinned: AtomicBool::new(false),
        })
        .manage(UpdaterState(tauri::async_runtime::Mutex::new(None)))
        .manage(DockHit(Mutex::new(HashMap::new())));

    #[cfg(windows)]
    {
        builder = builder.manage(SystemListenerState(Mutex::new(None)));
    }

    builder
        .invoke_handler(tauri::generate_handler![
            ws_url,
            overlay_bounds,
            agent_restart,
            app_version,
            updater_check,
            updater_download,
            updater_restart_to_update,
            settings_load,
            settings_save,
            hotkeys_status,
            open_folder,
            hide_command,
            toggle_chat,
            hide_chat,
            set_chat_pinned,
            start_chat_drag,
            set_window_glass,
            overlay_index,
            intro_active,
            monitors_list,
            dock_regions,
            dock_state_load,
            dock_state_save,
            dock_reset,
            show_settings
        ])
        .setup(|app| {
            let overlay = app.get_webview_window("overlay").expect("overlay window");
            #[cfg(not(windows))]
            overlay.set_ignore_cursor_events(true)?;

            let env_vals = load_effective_env();
            let (cmd_raw, panic_raw) = configured_hotkeys(&env_vals);
            let (initial_cmd_spec, initial_panic_spec) =
                match hotkeys::parse_hotkey_pair(&cmd_raw, &panic_raw) {
                    Ok(pair) => pair,
                    Err(e) => {
                        eprintln!("invalid configured hotkey in .env ({e}); falling back to defaults");
                        (
                            hotkeys::parse_hotkey(hotkeys::DEFAULT_COMMAND_HOTKEY, false)
                                .ok()
                                .flatten(),
                            None,
                        )
                    }
                };
            let init_cmd_label = format_command_menu_label(
                initial_cmd_spec
                    .as_ref()
                    .map(|s| s.canonical.as_str())
                    .unwrap_or(""),
            );
            let init_stop_label = format_stop_menu_label(
                initial_panic_spec
                    .as_ref()
                    .map(|s| s.canonical.as_str())
                    .unwrap_or(""),
            );

            #[cfg(windows)]
            {
                let primary = win::primary_bounds();
                if let Ok(mut map) = app.state::<OverlayBounds>().0.lock() {
                    map.insert("overlay".into(), primary);
                }
                attach_overlay_dpi_guard(app.handle(), &overlay);
                win::fit_overlay_window(&overlay, primary);
                let h_vis = app.handle().clone();
                win::watch_visibility(move |vis| {
                    let h = h_vis.clone();
                    let _ = h_vis.run_on_main_thread(move || {
                        let bounds_map = h
                            .state::<OverlayBounds>()
                            .0
                            .lock()
                            .map(|m| m.clone())
                            .unwrap_or_default();
                        for (label, w) in h.webview_windows() {
                            if !label.starts_with("overlay") {
                                continue;
                            }
                            if let Ok(raw) = w.hwnd() {
                                match vis {
                                    win::Visibility::Hidden => win::hide_overlay(raw.0 as isize),
                                    win::Visibility::Normal => {
                                        let b = bounds_map
                                            .get(&label)
                                            .copied()
                                            .unwrap_or_else(win::primary_bounds);
                                        win::show_overlay(raw.0 as isize, b);
                                    }
                                }
                            }
                            let _ = w.emit("visibility", vis);
                        }
                    });
                });

                // Create/fit DPI-exact click-through overlays for all monitors.
                sync_monitor_overlays(app.handle());
                start_dock_poll(app.handle().clone());
            }

            let type_cmd = MenuItem::with_id(app, "command", init_cmd_label, true, None::<&str>)?;
            let settings = MenuItem::with_id(app, "settings", "Settings…", true, None::<&str>)?;
            let stop = MenuItem::with_id(app, "stop", init_stop_label, true, None::<&str>)?;
            let restart = MenuItem::with_id(app, "restart", "Restart Assistant", true, None::<&str>)?;
            let logs = MenuItem::with_id(app, "logs", "Open Logs Folder", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit Alpha", true, None::<&str>)?;
            if let Ok(mut slot) = app.state::<TrayItems>().command.lock() {
                *slot = Some(type_cmd.clone());
            }
            if let Ok(mut slot) = app.state::<TrayItems>().stop.lock() {
                *slot = Some(stop.clone());
            }
            let sep1 = PredefinedMenuItem::separator(app)?;
            let sep2 = PredefinedMenuItem::separator(app)?;
            let menu = Menu::with_items(app, &[&type_cmd, &settings, &sep1, &stop, &restart, &logs, &sep2, &quit])?;
            TrayIconBuilder::with_id("deskai")
                .icon(APP_ICON.clone())
                .tooltip("Alpha")
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
                        open_settings(tray.app_handle());
                    }
                })
                .on_menu_event(|app, event| match event.id().as_ref() {
                    "command" => open_command(app, false),
                    "settings" => open_settings(app),
                    "stop" => {
                        let _ = app.emit_to("overlay", "panic-request", ());
                    }
                    "restart" => {
                        let h = app.clone();
                        std::thread::spawn(move || {
                            let _ = restart_agent_sync(&h.state::<Agent>());
                        });
                    }
                    "logs" => {
                        let _ = open_folder("data".into());
                    }
                    "quit" => app.exit(0),
                    _ => {}
                })
                .build(app)?;

            #[cfg(windows)]
            {
                let h_display = app.handle().clone();
                let h_cmd = app.handle().clone();
                let h_panic = app.handle().clone();
                let listener = win::start_system_listener(
                    move || {
                        let h = h_display.clone();
                        let _ = h_display.run_on_main_thread(move || sync_monitor_overlays(&h));
                    },
                    move || {
                        let h = h_cmd.clone();
                        let _ = h_cmd.run_on_main_thread(move || open_command(&h, true));
                    },
                    move || {
                        let _ = h_panic.emit_to("overlay", "panic-request", ());
                    },
                );
                if let Ok(status) = listener.apply_hotkeys(initial_cmd_spec, initial_panic_spec, false) {
                    update_tray_hotkey_labels(app.handle(), &status);
                }
                if let Ok(mut slot) = app.state::<SystemListenerState>().0.lock() {
                    *slot = Some(listener);
                }
            }

            if needs_setup() || std::env::var_os("DESKAI_OPEN_SETTINGS").is_some() {
                open_settings(app.handle());
            }
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running Alpha");
}
