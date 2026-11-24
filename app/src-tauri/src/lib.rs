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

struct CommandOpenedAt(Mutex<Option<Instant>>);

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

#[tauri::command]
fn settings_load() -> Result<serde_json::Value, String> {
    let example = std::fs::read_to_string(root_dir().join(".env.example")).unwrap_or_default();
    let mut values = parse_env(&example);
    let exists = env_path().exists();
    if exists {
        let current = std::fs::read_to_string(env_path()).map_err(|e| e.to_string())?;
        values.extend(parse_env(&current));
    }
    Ok(serde_json::json!({ "values": values, "path": env_path(), "exists": exists }))
}

/// Update the given keys in .env, keeping comments and order; new keys are appended.
#[tauri::command]
fn settings_save(values: HashMap<String, String>) -> Result<(), String> {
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
    std::fs::write(env_path(), out.join("\n") + "\n").map_err(|e| e.to_string())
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
    let primary = monitors
        .iter()
        .copied()
        .find(|m| m.primary)
        .unwrap_or_else(win::primary_bounds);
    let secondaries: Vec<win::MonitorBounds> = monitors.into_iter().filter(|m| !m.primary).collect();

    if let Ok(mut map) = app.state::<OverlayBounds>().0.lock() {
        map.insert("overlay".into(), primary);
    }
    if let Some(overlay) = app.get_webview_window("overlay") {
        let should_refit = overlay
            .hwnd()
            .map(|h| win::needs_refit(h.0 as isize, primary))
            .unwrap_or(true);
        if should_refit {
            win::fit_overlay_window(&overlay, primary);
        } else {
            let _ = overlay.emit("overlay-bounds-changed", primary);
        }
    }

    let mut active_labels: std::collections::HashSet<String> = std::collections::HashSet::new();
    active_labels.insert("overlay".into());

    for (idx, mon) in secondaries.into_iter().enumerate() {
        let label = format!("overlay-{}", idx + 1);
        active_labels.insert(label.clone());
        if let Ok(mut map) = app.state::<OverlayBounds>().0.lock() {
            map.insert(label.clone(), mon);
        }

        if let Some(existing) = app.get_webview_window(&label) {
            win::fit_overlay_window(&existing, mon);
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
                let _ = win_view.set_ignore_cursor_events(true);
                attach_overlay_dpi_guard(app, &win_view);
                win::fit_overlay_window(&win_view, mon);
            }
            Err(e) => eprintln!("could not create secondary overlay {label}: {e}"),
        }
    }

    // Close and clean up any overlays for unplugged monitors.
    let stale: Vec<String> = app
        .state::<OverlayBounds>()
        .0
        .lock()
        .ok()
        .map(|map| {
            map.keys()
                .filter(|k| k.starts_with("overlay-") && !active_labels.contains(*k))
                .cloned()
                .collect()
        })
        .unwrap_or_default();
    if !stale.is_empty() {
        if let Ok(mut map) = app.state::<OverlayBounds>().0.lock() {
            for k in &stale {
                map.remove(k);
            }
        }
        for k in stale {
            if let Some(w) = app.get_webview_window(&k) {
                let _ = w.close();
            }
        }
    }
}

#[cfg(windows)]
fn watch_monitors(app: AppHandle) {
    std::thread::spawn(move || {
        let mut last = win::list_monitors();
        loop {
            std::thread::sleep(std::time::Duration::from_millis(1000));
            let now = win::list_monitors();
            let layout_changed = now != last;
            let mut drifted = false;
            if !layout_changed {
                if let Ok(map) = app.state::<OverlayBounds>().0.lock() {
                    for (label, b) in map.iter() {
                        if let Some(w) = app.get_webview_window(label) {
                            if let Ok(h) = w.hwnd() {
                                if win::needs_refit(h.0 as isize, *b) {
                                    drifted = true;
                                    break;
                                }
                            }
                        }
                    }
                }
            }
            if layout_changed || drifted {
                last = now;
                let h = app.clone();
                let _ = app.run_on_main_thread(move || sync_monitor_overlays(&h));
            }
        }
    });
}

fn needs_setup() -> bool {
    let text = std::fs::read_to_string(env_path()).unwrap_or_default();
    parse_env(&text).get("DESKAI_API_KEY").map(|k| k.is_empty()).unwrap_or(true)
}

pub fn run() {
    tauri::Builder::default()
        .manage(spawn_agent())
        .manage(OverlayBounds(Mutex::new(HashMap::new())))
        .manage(CommandOpenedAt(Mutex::new(None)))
        .invoke_handler(tauri::generate_handler![
            ws_url, overlay_bounds, agent_restart, settings_load, settings_save, open_folder, hide_command
        ])
        .setup(|app| {
            let overlay = app.get_webview_window("overlay").expect("overlay window");
            overlay.set_ignore_cursor_events(true)?;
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

                // Create/fit DPI-exact click-through overlays for all monitors and keep
                // them synced across resolution, zoom scale, rotation, or hot-plug changes.
                sync_monitor_overlays(app.handle());
                watch_monitors(app.handle().clone());
            }

            let type_cmd = MenuItem::with_id(app, "command", "Type a command… (Ctrl+Shift+Space)", true, None::<&str>)?;
            let settings = MenuItem::with_id(app, "settings", "Settings…", true, None::<&str>)?;
            let stop = MenuItem::with_id(app, "stop", "Stop (Esc Esc)", true, None::<&str>)?;
            let restart = MenuItem::with_id(app, "restart", "Restart Assistant", true, None::<&str>)?;
            let logs = MenuItem::with_id(app, "logs", "Open Logs Folder", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit Deskai", true, None::<&str>)?;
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
                let handle = app.handle().clone();
                win::watch_command_hotkey(move || {
                    let h = handle.clone();
                    let _ = handle.run_on_main_thread(move || open_command(&h, true));
                });
            }

            if needs_setup() || std::env::var_os("DESKAI_OPEN_SETTINGS").is_some() {
                open_settings(app.handle());
            }
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running Deskai");
}
