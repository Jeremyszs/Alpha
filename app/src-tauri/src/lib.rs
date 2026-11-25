//! Deskai overlay shell.
//!
//! One transparent, click-through, never-activating window covers the primary
//! monitor and hosts the island, captions, ghost cursor and edge glow. A normal
//! Settings window edits the `.env` file. This file starts and restarts the
//! Python agent, keeps the overlay out of the way, and owns the tray.

use std::collections::HashMap;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, LogicalPosition, Manager, WebviewUrl, WebviewWindowBuilder, WindowEvent};

mod hotkeys;
#[cfg(windows)]
mod win;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

struct Agent {
    managed: bool, // false when DESKAI_NO_AGENT is set and the agent was started by hand
    token: String,
    port: String,
    child: Mutex<Option<Child>>,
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

fn start_agent_process(token: &str) -> Option<Child> {
    let mut cmd = Command::new("uv");
    cmd.args(["run", "--extra", "gpu", "--project"])
        .arg(agent_dir())
        .arg("deskai")
        .env("DESKAI_WS_TOKEN", token)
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
            win::kill_with_parent(&c);
            Some(c)
        }
        Err(e) => {
            eprintln!("could not start agent: {e}");
            None
        }
    }
}

fn spawn_agent() -> Agent {
    let managed = std::env::var_os("DESKAI_NO_AGENT").is_none();
    let token = random_token();
    let port = std::env::var("DESKAI_WS_PORT").unwrap_or_else(|_| "48765".into());
    let child = if managed { start_agent_process(&token) } else { None };
    Agent { managed, token, port, child: Mutex::new(child) }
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
    width: i32,
    height: i32,
}

#[tauri::command]
fn monitors_list() -> Vec<MonitorInfo> {
    #[cfg(windows)]
    {
        win::list_monitors()
            .into_iter()
            .enumerate()
            .map(|(index, m)| MonitorInfo { index, primary: m.primary, width: m.width, height: m.height })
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
        return Some(format!("ws://127.0.0.1:{}/?token={}", agent.port, agent.token));
    }
    let raw = std::fs::read_to_string(data_dir().join("ws.json")).ok()?;
    let v: serde_json::Value = serde_json::from_str(&raw).ok()?;
    v.get("url")?.as_str().map(str::to_owned)
}

/// Stop the agent (and the python under uv) and start it again with the same
/// token, so open windows reconnect on their own.
#[tauri::command]
fn agent_restart(agent: tauri::State<Agent>) -> Result<(), String> {
    if !agent.managed {
        return Err("The assistant was started by hand; restart it there.".into());
    }
    let mut slot = agent.child.lock().map_err(|e| e.to_string())?;
    if let Some(mut child) = slot.take() {
        let mut kill = Command::new("taskkill");
        kill.args(["/T", "/F", "/PID", &child.id().to_string()]);
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            kill.creation_flags(CREATE_NO_WINDOW);
        }
        let _ = kill.status();
        let _ = child.wait();
    }
    *slot = start_agent_process(&agent.token);
    if slot.is_some() {
        Ok(())
    } else {
        Err("Could not start the assistant. Is uv installed?".into())
    }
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
            v = v[1..v.len() - 1].replace("\\\"", "\"");
        }
        map.insert(k.trim().to_string(), v);
    }
    map
}

fn quote(v: &str) -> String {
    let needs = v.contains('#') || v.contains('"') || v.starts_with(' ') || v.ends_with(' ');
    if needs {
        format!("\"{}\"", v.replace('"', "\\\""))
    } else {
        v.to_string()
    }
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
    let hotkeys_touched = values.contains_key("DESKAI_COMMAND_HOTKEY")
        || values.contains_key("DESKAI_PANIC_HOTKEY");

    let mut live_status = current_hotkey_status(&app);
    if hotkeys_touched {
        let mut merged = load_effective_env();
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
    std::fs::write(env_path(), out.join("\n") + "\n").map_err(|e| e.to_string())?;
    let ui: HashMap<&String, &String> = values
        .iter()
        .filter(|(k, _)| k.starts_with("DESKAI_UI_") || k.starts_with("DESKAI_DOCK_"))
        .collect();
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

fn open_command(app: &AppHandle, toggle: bool) {
    const W: f64 = 520.0;
    const H: f64 = 64.0;
    if let Some(w) = app.get_webview_window("command") {
        if toggle && w.is_visible().unwrap_or(false) {
            let _ = w.hide();
            return;
        }
        mark_command_opened(app);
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
        .title("Deskai Command")
        .inner_size(W, H)
        .transparent(true)
        .decorations(false)
        .always_on_top(true)
        .skip_taskbar(true)
        .resizable(false)
        .shadow(false)
        .focused(true);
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
                win::focus_command_window(raw.0 as isize);
            }
            let _ = w.set_focus();
            let _ = w.emit("command-open", ());
        }
        Err(e) => eprintln!("could not open command bar: {e}"),
    }
}

fn open_settings(app: &AppHandle) {
    if let Some(w) = app.get_webview_window("settings") {
        let _ = w.unminimize();
        let _ = w.show();
        let _ = w.set_focus();
        return;
    }
    let built = WebviewWindowBuilder::new(app, "settings", WebviewUrl::App("settings.html".into()))
        .title("Deskai Settings")
        .background_color(tauri::window::Color(0, 0, 0, 255))
        .inner_size(880.0, 640.0)
        .min_inner_size(740.0, 520.0)
        .center()
        .build();
    if let Err(e) = built {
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
        .title("Deskai")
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
            if ticks % 120 == 0 {
                ignoring.clear(); // display changes reset click-through; re-assert now and then
            }
            if ticks % 60 == 0 {
                for (label, w) in app.webview_windows() {
                    if label.starts_with("overlay") {
                        if let Ok(h) = w.hwnd() {
                            win::raise_topmost(h.0 as isize);
                        }
                    }
                }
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
                    if let Some(w) = app.get_webview_window(&label) {
                        if let Ok(h) = w.hwnd() {
                            win::set_click_through(h.0 as isize, true);
                        }
                    }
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
                    if let Some(w) = app.get_webview_window(&label) {
                        if let Ok(h) = w.hwnd() {
                            win::set_click_through(h.0 as isize, want_ignore);
                        }
                    }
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
        .manage(spawn_agent())
        .manage(OverlayBounds(Mutex::new(HashMap::new())))
        .manage(TrayItems {
            command: Mutex::new(None),
            stop: Mutex::new(None),
        })
        .manage(CommandOpenedAt(Mutex::new(None)))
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
            settings_load,
            settings_save,
            hotkeys_status,
            open_folder,
            hide_command,
            overlay_index,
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
                let hwnd = overlay.hwnd()?.0 as isize;
                win::watch_visibility(hwnd, overlay.clone());

                // Create/fit DPI-exact click-through overlays for all monitors.
                sync_monitor_overlays(app.handle());
                start_dock_poll(app.handle().clone());
            }

            let type_cmd = MenuItem::with_id(app, "command", init_cmd_label, true, None::<&str>)?;
            let settings = MenuItem::with_id(app, "settings", "Settings…", true, None::<&str>)?;
            let stop = MenuItem::with_id(app, "stop", init_stop_label, true, None::<&str>)?;
            let restart = MenuItem::with_id(app, "restart", "Restart Assistant", true, None::<&str>)?;
            let logs = MenuItem::with_id(app, "logs", "Open Logs Folder", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit Deskai", true, None::<&str>)?;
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
                .icon(app.default_window_icon().cloned().expect("icon"))
                .tooltip("Deskai")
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
                        let _ = agent_restart(app.state::<Agent>());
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
        .expect("error while running Deskai");
}
