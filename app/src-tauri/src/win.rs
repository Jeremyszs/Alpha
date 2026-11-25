//! Win32 details: no-activate overlay styles, fullscreen detection, display
//! topology hot-plug listening (`WM_DISPLAYCHANGE`), live global hotkeys
//! (`RegisterHotKey`), and tying the agent process tree to our lifetime.

use std::collections::{HashMap, HashSet};
use std::ffi::c_void;
use std::os::windows::io::AsRawHandle;
use std::process::Child;
use std::sync::{mpsc, Arc, Mutex};
use std::time::Duration;

use serde::Serialize;
use tauri::{Emitter, PhysicalPosition, PhysicalSize, WebviewWindow};
use windows::core::{w, BOOL, PCWSTR};
use windows::Win32::Foundation::{
    GetLastError, ERROR_HOTKEY_ALREADY_REGISTERED, HANDLE, HINSTANCE, HWND, LPARAM, LRESULT,
    POINT, RECT, WPARAM,
};
use windows::Win32::Graphics::Gdi::{
    EnumDisplayMonitors, GetMonitorInfoW, MonitorFromPoint, MonitorFromWindow, HDC, HMONITOR,
    MONITORINFO, MONITOR_DEFAULTTONEAREST, MONITOR_DEFAULTTOPRIMARY,
};
use windows::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
    SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
};
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::System::Threading::{AttachThreadInput, GetCurrentThreadId};
use windows::Win32::UI::HiDpi::{GetDpiForMonitor, GetDpiForWindow, MDT_EFFECTIVE_DPI};
use windows::Win32::UI::Input::KeyboardAndMouse::{
    RegisterHotKey, UnregisterHotKey, HOT_KEY_MODIFIERS, MOD_ALT, MOD_CONTROL, MOD_NOREPEAT,
    MOD_SHIFT, MOD_WIN,
};
use windows::Win32::UI::Shell::{
    SHQueryUserNotificationState, QUNS_PRESENTATION_MODE, QUNS_RUNNING_D3D_FULL_SCREEN,
};
use windows::Win32::UI::WindowsAndMessaging::{
    BringWindowToTop, CreateWindowExW, DefWindowProcW, DispatchMessageW, GetClassNameW,
    GetForegroundWindow, GetMessageW, GetWindowLongPtrW, GetWindowRect, GetWindowThreadProcessId,
    IsWindowVisible, KillTimer, PostMessageW, RegisterClassW, SetForegroundWindow, SetTimer,
    SetWindowLongPtrW, SetWindowPos, ShowWindow, TranslateMessage, GWL_EXSTYLE, GWL_STYLE,
    GWLP_USERDATA, HWND_TOPMOST, MSG, SPI_SETWORKAREA, SWP_FRAMECHANGED, SWP_NOACTIVATE,
    SWP_SHOWWINDOW, SW_HIDE, SW_SHOW, SW_SHOWNOACTIVATE, WM_APP, WM_DEVICECHANGE,
    WM_DISPLAYCHANGE, WM_DPICHANGED, WM_HOTKEY, WM_SETTINGCHANGE, WM_TIMER, WNDCLASSW, WS_CAPTION,
    WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST, WS_POPUP,
};

use crate::hotkeys::{HotkeySlotStatus, HotkeySpec, HotkeyStatus};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
pub struct MonitorBounds {
    pub left: i32,
    pub top: i32,
    pub width: i32,
    pub height: i32,
    pub dpi: u32,
    pub primary: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct OverlayReconcilePlan {
    pub primary: MonitorBounds,
    pub primary_changed: bool,
    /// `(label, target_bounds, changed_or_new)` for every secondary monitor.
    pub secondaries: Vec<(String, MonitorBounds, bool)>,
    /// Stale `overlay-*` window labels to close (e.g. unplugged monitors).
    pub to_close: Vec<String>,
}

const MONITORINFOF_PRIMARY: u32 = 1;
const HOTKEY_ID_COMMAND: i32 = 1;
const HOTKEY_ID_PANIC: i32 = 2;
const WM_APP_APPLY_HOTKEYS: u32 = WM_APP + 1;
const TIMER_DISPLAY_DEBOUNCE: usize = 1;
const TIMER_DRIFT_GUARD: usize = 2;
const DBT_DEVNODES_CHANGED: usize = 0x0007;

fn hwnd(raw: isize) -> HWND {
    HWND(raw as *mut c_void)
}

fn monitor_info(m: HMONITOR) -> MONITORINFO {
    let mut info = MONITORINFO {
        cbSize: std::mem::size_of::<MONITORINFO>() as u32,
        ..Default::default()
    };
    unsafe {
        let _ = GetMonitorInfoW(m, &mut info);
    }
    info
}

fn monitor_rect(m: HMONITOR) -> RECT {
    monitor_info(m).rcMonitor
}

fn monitor_dpi(m: HMONITOR) -> u32 {
    let mut x = 96u32;
    let mut y = 96u32;
    unsafe {
        if GetDpiForMonitor(m, MDT_EFFECTIVE_DPI, &mut x, &mut y).is_ok() && x > 0 {
            return x;
        }
    }
    96
}

fn primary_handle() -> HMONITOR {
    unsafe { MonitorFromPoint(POINT { x: 0, y: 0 }, MONITOR_DEFAULTTOPRIMARY) }
}

fn primary_rect() -> RECT {
    monitor_rect(primary_handle())
}

pub fn primary_bounds() -> MonitorBounds {
    let hmon = primary_handle();
    let r = monitor_rect(hmon);
    MonitorBounds {
        left: r.left,
        top: r.top,
        width: r.right - r.left,
        height: r.bottom - r.top,
        dpi: monitor_dpi(hmon),
        primary: true,
    }
}

pub fn list_monitors() -> Vec<MonitorBounds> {
    unsafe extern "system" fn cb(
        hmon: HMONITOR,
        _hdc: HDC,
        _rect: *mut RECT,
        data: LPARAM,
    ) -> BOOL {
        let out = &mut *(data.0 as *mut Vec<MonitorBounds>);
        let info = monitor_info(hmon);
        let r = info.rcMonitor;
        out.push(MonitorBounds {
            left: r.left,
            top: r.top,
            width: r.right - r.left,
            height: r.bottom - r.top,
            dpi: monitor_dpi(hmon),
            primary: (info.dwFlags & MONITORINFOF_PRIMARY) != 0,
        });
        BOOL(1)
    }

    let mut monitors: Vec<MonitorBounds> = Vec::new();
    unsafe {
        let _ = EnumDisplayMonitors(
            None,
            None,
            Some(cb),
            LPARAM(&mut monitors as *mut Vec<MonitorBounds> as isize),
        );
    }
    monitors.sort_by_key(|m| (!m.primary, m.left, m.top));
    monitors
}

/// Compute the deterministic set of overlay updates/creations/closures needed
/// to reconcile `existing` overlay windows with the current display topology.
pub fn plan_overlay_reconciliation(
    existing: &HashMap<String, MonitorBounds>,
    open_secondary_labels: &[String],
    monitors: &[MonitorBounds],
    fallback_primary: MonitorBounds,
) -> OverlayReconcilePlan {
    let primary = monitors
        .iter()
        .copied()
        .find(|m| m.primary)
        .unwrap_or(fallback_primary);
    let primary_changed = existing.get("overlay").copied() != Some(primary);

    let mut active_labels: HashSet<String> = HashSet::new();
    active_labels.insert("overlay".into());

    let mut secondaries = Vec::new();
    for (idx, mon) in monitors.iter().copied().filter(|m| !m.primary).enumerate() {
        let label = format!("overlay-{}", idx + 1);
        active_labels.insert(label.clone());
        let changed = existing.get(&label).copied() != Some(mon);
        secondaries.push((label, mon, changed));
    }

    let mut stale_set: HashSet<String> = HashSet::new();
    for k in existing.keys() {
        if k.starts_with("overlay-") && !active_labels.contains(k) {
            stale_set.insert(k.clone());
        }
    }
    for k in open_secondary_labels {
        if k.starts_with("overlay-") && !active_labels.contains(k) {
            stale_set.insert(k.clone());
        }
    }
    let mut to_close: Vec<String> = stale_set.into_iter().collect();
    to_close.sort();

    OverlayReconcilePlan {
        primary,
        primary_changed,
        secondaries,
        to_close,
    }
}

/// Never take focus, stay out of Alt+Tab, sit above everything, and cover the
/// given monitor bounds. Tauri already made the window click-through.
pub fn make_overlay_bounds(raw: isize, b: MonitorBounds) {
    let h = hwnd(raw);
    unsafe {
        let ex = GetWindowLongPtrW(h, GWL_EXSTYLE);
        let add = (WS_EX_NOACTIVATE.0 | WS_EX_TOOLWINDOW.0 | WS_EX_TOPMOST.0) as isize;
        SetWindowLongPtrW(h, GWL_EXSTYLE, ex | add);
    }
    show_bounds(raw, b);
}

/// Fit both the Win32 HWND and Tauri/WebView2 controller to exact physical monitor
/// pixels. Performs a two-pass move so crossing a DPI boundary (WM_DPICHANGED)
/// never leaves the overlay shrunk or clipped.
pub fn fit_overlay_window(window: &WebviewWindow, b: MonitorBounds) {
    let target_w = b.width.max(1);
    let target_h = (b.height - 1).max(1);
    if let Ok(raw) = window.hwnd() {
        make_overlay_bounds(raw.0 as isize, b);
    }
    // Sync Tauri + WebView2 controller bounds in exact physical pixels.
    let _ = window.set_position(PhysicalPosition::new(b.left, b.top));
    let _ = window.set_size(PhysicalSize::new(target_w as u32, target_h as u32));
    // Re-assert Win32 physical bounds after any WM_DPICHANGED triggered by the move.
    if let Ok(raw) = window.hwnd() {
        show_bounds(raw.0 as isize, b);
    }
    let _ = window.emit("overlay-bounds-changed", b);
}

/// Returns true if a visible overlay HWND has drifted from its target monitor rect.
pub fn needs_refit(raw: isize, b: MonitorBounds) -> bool {
    let h = hwnd(raw);
    unsafe {
        if !IsWindowVisible(h).as_bool() {
            return false;
        }
        let mut r = RECT::default();
        if GetWindowRect(h, &mut r).is_err() {
            return false;
        }
        let target_h = (b.height - 1).max(1);
        r.left != b.left
            || r.top != b.top
            || (r.right - r.left) != b.width
            || (r.bottom - r.top) != target_h
    }
}

fn show_bounds(raw: isize, b: MonitorBounds) {
    let h = hwnd(raw);
    let target_w = b.width.max(1);
    let target_h = (b.height - 1).max(1);
    let flags = SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_FRAMECHANGED;
    unsafe {
        let _ = ShowWindow(h, SW_SHOWNOACTIVATE);
        // Pass 1: move onto the target monitor so Windows updates the window's DPI context.
        let _ = SetWindowPos(h, Some(HWND_TOPMOST), b.left, b.top, target_w, target_h, flags);
        // Pass 2: re-apply exact physical pixels after any WM_DPICHANGED scaling adjustment.
        let _ = SetWindowPos(h, Some(HWND_TOPMOST), b.left, b.top, target_w, target_h, flags);
    }
}

fn show(raw: isize) {
    show_bounds(raw, primary_bounds());
}

fn hide(raw: isize) {
    unsafe {
        let _ = ShowWindow(hwnd(raw), SW_HIDE);
    }
}

#[derive(Clone, Copy, PartialEq, Serialize)]
#[serde(rename_all = "lowercase")]
enum Visibility {
    Normal,
    Covered,
    Hidden,
}

fn class_name(h: HWND) -> String {
    let mut buf = [0u16; 128];
    let n = unsafe { GetClassNameW(h, &mut buf) } as usize;
    String::from_utf16_lossy(&buf[..n])
}

fn classify(own: HWND) -> Visibility {
    unsafe {
        if let Ok(state) = SHQueryUserNotificationState() {
            if state == QUNS_RUNNING_D3D_FULL_SCREEN || state == QUNS_PRESENTATION_MODE {
                return Visibility::Hidden;
            }
        }
        let fg = GetForegroundWindow();
        if fg.is_invalid() || fg == own {
            return Visibility::Normal;
        }
        let class = class_name(fg);
        if matches!(
            class.as_str(),
            "Progman" | "WorkerW" | "Shell_TrayWnd" | "Shell_SecondaryTrayWnd"
        ) {
            return Visibility::Normal;
        }
        let mut r = RECT::default();
        if GetWindowRect(fg, &mut r).is_err() {
            return Visibility::Normal;
        }
        let mon = monitor_rect(MonitorFromWindow(fg, MONITOR_DEFAULTTONEAREST));
        let primary = primary_rect();
        let on_primary = mon.left == primary.left && mon.top == primary.top;
        let covers = r.left <= mon.left
            && r.top <= mon.top
            && r.right >= mon.right
            && r.bottom >= mon.bottom;
        let style = GetWindowLongPtrW(fg, GWL_STYLE) as u32;
        // Borderless fullscreen (games, video) has no caption; a maximized
        // window with an auto-hide taskbar does.
        if on_primary && covers && style & WS_CAPTION.0 != WS_CAPTION.0 {
            return Visibility::Hidden;
        }
        // Does the foreground window sit behind the pill area at top-center?
        // The pill is laid out in CSS pixels; window rects are physical, so
        // scale by the display zoom (1.25 at 125%).
        let scale = GetDpiForWindow(own).max(96) as i32;
        let px = |css: i32| css * scale / 96;
        let cx = (primary.left + primary.right) / 2;
        let zone = RECT {
            left: cx - px(300),
            top: primary.top,
            right: cx + px(300),
            bottom: primary.top + px(80),
        };
        let overlaps =
            r.left < zone.right && r.right > zone.left && r.top < zone.bottom && r.bottom > zone.top;
        if overlaps {
            Visibility::Covered
        } else {
            Visibility::Normal
        }
    }
}

pub fn watch_visibility(raw: isize, window: WebviewWindow) {
    std::thread::spawn(move || {
        let mut last = Visibility::Normal;
        loop {
            std::thread::sleep(Duration::from_millis(250));
            let now = classify(hwnd(raw));
            if now == last {
                continue;
            }
            match (last, now) {
                (_, Visibility::Hidden) => hide(raw),
                (Visibility::Hidden, _) => show(raw),
                _ => {}
            }
            last = now;
            let _ = window.emit("visibility", now);
        }
    });
}

/// Put the agent (and the python it spawns) in a job that dies with us.
pub fn kill_with_parent(child: &Child) {
    unsafe {
        let Ok(job) = CreateJobObjectW(None, None) else { return };
        let mut info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        let _ = SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            &info as *const _ as *const c_void,
            std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
        );
        let _ = AssignProcessToJobObject(job, HANDLE(child.as_raw_handle()));
        // The job handle stays open for the life of the process on purpose.
    }
}

/// Reliably bring the Spotlight command window to the foreground even when
/// triggered from a global hotkey while another app holds focus.
pub fn focus_command_window(raw: isize) {
    let h = hwnd(raw);
    unsafe {
        let fg = GetForegroundWindow();
        let fg_tid = if !fg.is_invalid() {
            GetWindowThreadProcessId(fg, None)
        } else {
            0
        };
        let cur_tid = GetCurrentThreadId();
        let attached = fg_tid != 0
            && fg_tid != cur_tid
            && AttachThreadInput(cur_tid, fg_tid, true).as_bool();
        let _ = ShowWindow(h, SW_SHOW);
        let _ = BringWindowToTop(h);
        let _ = SetForegroundWindow(h);
        if attached {
            let _ = AttachThreadInput(cur_tid, fg_tid, false);
        }
    }
}

// ---------------------------------------------------------------- system listener (WM_DISPLAYCHANGE + live hotkeys)

struct HotkeyApplyRequest {
    command: Option<HotkeySpec>,
    panic: Option<HotkeySpec>,
    rollback_on_error: bool,
    reply: mpsc::Sender<Result<HotkeyStatus, String>>,
}

struct ListenerShared {
    pending: Mutex<Option<HotkeyApplyRequest>>,
    status: Mutex<HotkeyStatus>,
}

struct ListenerContext {
    shared: Arc<ListenerShared>,
    active_command: Option<HotkeySpec>,
    active_panic: Option<HotkeySpec>,
    last_monitors: Vec<MonitorBounds>,
    on_display_change: Box<dyn Fn() + Send>,
    on_command_hotkey: Box<dyn Fn() + Send>,
    on_panic_hotkey: Box<dyn Fn() + Send>,
}

pub struct SystemListenerHandle {
    hwnd_raw: isize,
    shared: Arc<ListenerShared>,
}

impl SystemListenerHandle {
    /// Atomically update global `RegisterHotKey` bindings on the Win32 listener thread.
    pub fn apply_hotkeys(
        &self,
        command: Option<HotkeySpec>,
        panic: Option<HotkeySpec>,
        rollback_on_error: bool,
    ) -> Result<HotkeyStatus, String> {
        if self.hwnd_raw == 0 {
            return Err("System hotkey listener is not running.".into());
        }
        let (tx, rx) = mpsc::channel();
        {
            let mut slot = self.shared.pending.lock().map_err(|e| e.to_string())?;
            *slot = Some(HotkeyApplyRequest {
                command,
                panic,
                rollback_on_error,
                reply: tx,
            });
        }
        unsafe {
            PostMessageW(Some(hwnd(self.hwnd_raw)), WM_APP_APPLY_HOTKEYS, WPARAM(0), LPARAM(0))
                .map_err(|e| format!("Failed to notify hotkey listener: {e}"))?;
        }
        rx.recv_timeout(Duration::from_secs(3))
            .map_err(|_| "Timed out waiting for Windows hotkey registration.".to_string())?
    }

    pub fn status(&self) -> HotkeyStatus {
        self.shared
            .status
            .lock()
            .map(|s| s.clone())
            .unwrap_or_default()
    }
}

fn win32_modifiers(spec: &HotkeySpec) -> HOT_KEY_MODIFIERS {
    let mut mods = MOD_NOREPEAT;
    if spec.ctrl {
        mods |= MOD_CONTROL;
    }
    if spec.alt {
        mods |= MOD_ALT;
    }
    if spec.shift {
        mods |= MOD_SHIFT;
    }
    if spec.win {
        mods |= MOD_WIN;
    }
    mods
}

fn register_slot(h: HWND, id: i32, role: &str, spec: &HotkeySpec) -> Result<(), String> {
    unsafe {
        if RegisterHotKey(Some(h), id, win32_modifiers(spec), spec.vk).is_ok() {
            return Ok(());
        }
        let err = GetLastError();
        if err == ERROR_HOTKEY_ALREADY_REGISTERED {
            Err(format!(
                "Could not register {role} shortcut {}: already in use by another application.",
                spec.canonical
            ))
        } else {
            Err(format!(
                "Could not register {role} shortcut {} (Windows error {}).",
                spec.canonical, err.0
            ))
        }
    }
}

fn unregister_slot(h: HWND, id: i32) {
    unsafe {
        let _ = UnregisterHotKey(Some(h), id);
    }
}

fn apply_hotkeys_on_thread(h: HWND, ctx: &mut ListenerContext, req: HotkeyApplyRequest) {
    let prev_command = ctx.active_command.clone();
    let prev_panic = ctx.active_panic.clone();

    if prev_command.is_some() {
        unregister_slot(h, HOTKEY_ID_COMMAND);
    }
    if prev_panic.is_some() {
        unregister_slot(h, HOTKEY_ID_PANIC);
    }

    let mut cmd_status = HotkeySlotStatus {
        configured: req
            .command
            .as_ref()
            .map(|s| s.canonical.clone())
            .unwrap_or_default(),
        active: false,
        error: None,
    };
    let mut panic_status = HotkeySlotStatus {
        configured: req
            .panic
            .as_ref()
            .map(|s| s.canonical.clone())
            .unwrap_or_default(),
        active: false,
        error: None,
    };

    let mut new_command: Option<HotkeySpec> = None;
    let mut new_panic: Option<HotkeySpec> = None;
    let mut errors: Vec<String> = Vec::new();

    if let Some(spec) = req.command {
        match register_slot(h, HOTKEY_ID_COMMAND, "Spotlight", &spec) {
            Ok(()) => {
                cmd_status.active = true;
                new_command = Some(spec);
            }
            Err(msg) => {
                cmd_status.error = Some(msg.clone());
                errors.push(msg);
            }
        }
    }

    if let Some(spec) = req.panic {
        match register_slot(h, HOTKEY_ID_PANIC, "Panic", &spec) {
            Ok(()) => {
                panic_status.active = true;
                new_panic = Some(spec);
            }
            Err(msg) => {
                panic_status.error = Some(msg.clone());
                errors.push(msg);
            }
        }
    }

    if !errors.is_empty() && req.rollback_on_error {
        // Roll back newly registered hotkeys and restore the previous working bindings.
        if new_command.is_some() {
            unregister_slot(h, HOTKEY_ID_COMMAND);
        }
        if new_panic.is_some() {
            unregister_slot(h, HOTKEY_ID_PANIC);
        }
        ctx.active_command = None;
        ctx.active_panic = None;
        if let Some(prev) = prev_command {
            if register_slot(h, HOTKEY_ID_COMMAND, "Spotlight", &prev).is_ok() {
                ctx.active_command = Some(prev);
            }
        }
        if let Some(prev) = prev_panic {
            if register_slot(h, HOTKEY_ID_PANIC, "Panic", &prev).is_ok() {
                ctx.active_panic = Some(prev);
            }
        }
        let _ = req.reply.send(Err(errors.join(" ")));
        return;
    }

    ctx.active_command = new_command;
    ctx.active_panic = new_panic;
    let status = HotkeyStatus {
        command: cmd_status,
        panic: panic_status,
    };
    if let Ok(mut guard) = ctx.shared.status.lock() {
        *guard = status.clone();
    }
    if !errors.is_empty() {
        eprintln!("hotkey registration warning: {}", errors.join(" "));
    }
    let _ = req.reply.send(Ok(status));
}

unsafe extern "system" fn listener_wndproc(
    h: HWND,
    msg: u32,
    wparam: WPARAM,
    lparam: LPARAM,
) -> LRESULT {
    let ptr = GetWindowLongPtrW(h, GWLP_USERDATA) as *mut ListenerContext;
    if !ptr.is_null() {
        let ctx = &mut *ptr;
        match msg {
            WM_DISPLAYCHANGE | WM_DPICHANGED => {
                let _ = SetTimer(Some(h), TIMER_DISPLAY_DEBOUNCE, 180, None);
                return LRESULT(0);
            }
            WM_SETTINGCHANGE => {
                if wparam.0 == 0 || wparam.0 == SPI_SETWORKAREA.0 as usize {
                    let _ = SetTimer(Some(h), TIMER_DISPLAY_DEBOUNCE, 180, None);
                }
            }
            WM_DEVICECHANGE => {
                if wparam.0 == DBT_DEVNODES_CHANGED {
                    let _ = SetTimer(Some(h), TIMER_DISPLAY_DEBOUNCE, 250, None);
                }
            }
            WM_TIMER => {
                if wparam.0 == TIMER_DISPLAY_DEBOUNCE {
                    let _ = KillTimer(Some(h), TIMER_DISPLAY_DEBOUNCE);
                    ctx.last_monitors = list_monitors();
                    (ctx.on_display_change)();
                    return LRESULT(0);
                }
                if wparam.0 == TIMER_DRIFT_GUARD {
                    let now = list_monitors();
                    if now != ctx.last_monitors {
                        ctx.last_monitors = now;
                        (ctx.on_display_change)();
                    }
                    return LRESULT(0);
                }
            }
            WM_HOTKEY => {
                let id = wparam.0 as i32;
                if id == HOTKEY_ID_COMMAND {
                    (ctx.on_command_hotkey)();
                    return LRESULT(0);
                }
                if id == HOTKEY_ID_PANIC {
                    (ctx.on_panic_hotkey)();
                    return LRESULT(0);
                }
            }
            WM_APP_APPLY_HOTKEYS => {
                let req = ctx.shared.pending.lock().ok().and_then(|mut s| s.take());
                if let Some(req) = req {
                    apply_hotkeys_on_thread(h, ctx, req);
                }
                return LRESULT(0);
            }
            _ => {}
        }
    }
    DefWindowProcW(h, msg, wparam, lparam)
}

/// Start a hidden top-level Win32 message window on a dedicated thread to listen
/// for display topology changes (`WM_DISPLAYCHANGE`, `WM_SETTINGCHANGE`,
/// `WM_DPICHANGED`, `WM_DEVICECHANGE`) and manage live global `RegisterHotKey`
/// bindings without restarting Deskai.
pub fn start_system_listener<D, C, P>(
    on_display_change: D,
    on_command_hotkey: C,
    on_panic_hotkey: P,
) -> SystemListenerHandle
where
    D: Fn() + Send + 'static,
    C: Fn() + Send + 'static,
    P: Fn() + Send + 'static,
{
    let shared = Arc::new(ListenerShared {
        pending: Mutex::new(None),
        status: Mutex::new(HotkeyStatus::default()),
    });
    let shared_thread = Arc::clone(&shared);
    let (ready_tx, ready_rx) = mpsc::channel::<isize>();

    std::thread::spawn(move || unsafe {
        let hinstance: HINSTANCE = GetModuleHandleW(None).map(Into::into).unwrap_or_default();
        let class_name: PCWSTR = w!("DeskaiSystemListener");
        let wc = WNDCLASSW {
            lpfnWndProc: Some(listener_wndproc),
            hInstance: hinstance,
            lpszClassName: class_name,
            ..Default::default()
        };
        let _ = RegisterClassW(&wc);

        // Top-level hidden tool window (NOT HWND_MESSAGE) so Windows delivers
        // broadcast WM_DISPLAYCHANGE and WM_SETTINGCHANGE messages.
        let Ok(h) = CreateWindowExW(
            WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,
            class_name,
            w!("DeskaiSystemListener"),
            WS_POPUP,
            0,
            0,
            0,
            0,
            None,
            None,
            Some(hinstance),
            None,
        ) else {
            eprintln!("could not create DeskaiSystemListener window");
            let _ = ready_tx.send(0);
            return;
        };

        let ctx = Box::new(ListenerContext {
            shared: shared_thread,
            active_command: None,
            active_panic: None,
            last_monitors: list_monitors(),
            on_display_change: Box::new(on_display_change),
            on_command_hotkey: Box::new(on_command_hotkey),
            on_panic_hotkey: Box::new(on_panic_hotkey),
        });
        let ctx_ptr = Box::into_raw(ctx);
        SetWindowLongPtrW(h, GWLP_USERDATA, ctx_ptr as isize);

        // Gentle 3s fallback safety timer for virtual displays / RDP / drift.
        let _ = SetTimer(Some(h), TIMER_DRIFT_GUARD, 3000, None);

        let _ = ready_tx.send(h.0 as isize);

        let mut msg = MSG::default();
        while GetMessageW(&mut msg, None, 0, 0).as_bool() {
            let _ = TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }

        // Cleanup on thread exit (rare, process lifetime).
        SetWindowLongPtrW(h, GWLP_USERDATA, 0);
        let _ = Box::from_raw(ctx_ptr);
    });

    let hwnd_raw = ready_rx.recv_timeout(Duration::from_secs(3)).unwrap_or(0);
    SystemListenerHandle { hwnd_raw, shared }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn mon(left: i32, top: i32, width: i32, height: i32, dpi: u32, primary: bool) -> MonitorBounds {
        MonitorBounds {
            left,
            top,
            width,
            height,
            dpi,
            primary,
        }
    }

    #[test]
    fn reconcile_hotplug_add_reposition_and_unplug() {
        let p = mon(0, 0, 1920, 1080, 96, true);
        let s1 = mon(1920, 0, 2560, 1440, 144, false);
        let s2 = mon(-1920, 0, 1920, 1080, 96, false);

        // 1. Initial single-monitor -> plug in secondary s1
        let mut existing = HashMap::new();
        existing.insert("overlay".into(), p);
        let plan = plan_overlay_reconciliation(&existing, &[], &[p, s1], p);
        assert!(!plan.primary_changed);
        assert_eq!(plan.secondaries, vec![("overlay-1".into(), s1, true)]);
        assert!(plan.to_close.is_empty());

        // 2. Plug in second secondary s2 (sorted left-of-primary) -> overlay-1 & overlay-2 updated
        existing.insert("overlay-1".into(), s1);
        let mut monitors = vec![p, s1, s2];
        monitors.sort_by_key(|m| (!m.primary, m.left, m.top));
        let plan2 = plan_overlay_reconciliation(&existing, &["overlay-1".into()], &monitors, p);
        assert_eq!(plan2.secondaries.len(), 2);
        assert_eq!(plan2.secondaries[0], ("overlay-1".into(), s2, true));
        assert_eq!(plan2.secondaries[1], ("overlay-2".into(), s1, true));
        assert!(plan2.to_close.is_empty());

        // 3. Unplug s2 -> overlay-2 must be closed and overlay-1 refit to s1
        existing.insert("overlay-1".into(), s2);
        existing.insert("overlay-2".into(), s1);
        let plan3 = plan_overlay_reconciliation(
            &existing,
            &["overlay-1".into(), "overlay-2".into()],
            &[p, s1],
            p,
        );
        assert_eq!(plan3.secondaries, vec![("overlay-1".into(), s1, true)]);
        assert_eq!(plan3.to_close, vec!["overlay-2".to_string()]);
    }

    #[test]
    fn reconcile_detects_primary_dpi_or_reposition_change() {
        let p_old = mon(0, 0, 1920, 1080, 96, true);
        let p_new = mon(0, 0, 1920, 1080, 120, true);
        let mut existing = HashMap::new();
        existing.insert("overlay".into(), p_old);
        let plan = plan_overlay_reconciliation(&existing, &[], &[p_new], p_new);
        assert!(plan.primary_changed);
        assert_eq!(plan.primary, p_new);
    }
}
