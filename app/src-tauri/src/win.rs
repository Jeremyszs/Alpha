//! Win32 details: no-activate overlay styles, fullscreen detection, and tying
//! the agent process tree to our lifetime.

use std::ffi::c_void;
use std::os::windows::io::AsRawHandle;
use std::process::Child;
use std::time::Duration;

use serde::Serialize;
use tauri::{Emitter, PhysicalPosition, PhysicalSize, WebviewWindow};
use windows::core::BOOL;
use windows::Win32::Foundation::{HANDLE, HWND, LPARAM, POINT, RECT};
use windows::Win32::Graphics::Gdi::{
    EnumDisplayMonitors, GetMonitorInfoW, MonitorFromPoint, MonitorFromWindow, HDC, HMONITOR,
    MONITORINFO, MONITOR_DEFAULTTONEAREST, MONITOR_DEFAULTTOPRIMARY,
};
use windows::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
    SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
};
use windows::Win32::System::Threading::{AttachThreadInput, GetCurrentThreadId};
use windows::Win32::UI::HiDpi::{GetDpiForMonitor, GetDpiForWindow, MDT_EFFECTIVE_DPI};
use windows::Win32::UI::Input::KeyboardAndMouse::{
    RegisterHotKey, MOD_CONTROL, MOD_NOREPEAT, MOD_SHIFT, VK_SPACE,
};
use windows::Win32::UI::Shell::{
    SHQueryUserNotificationState, QUNS_PRESENTATION_MODE, QUNS_RUNNING_D3D_FULL_SCREEN,
};
use windows::Win32::UI::WindowsAndMessaging::{
    BringWindowToTop, GetClassNameW, GetForegroundWindow, GetMessageW, GetWindowLongPtrW,
    GetWindowRect, GetWindowThreadProcessId, IsWindowVisible, SetForegroundWindow,
    SetWindowLongPtrW, SetWindowPos, ShowWindow, GWL_EXSTYLE, GWL_STYLE, HWND_TOPMOST, MSG,
    SWP_FRAMECHANGED, SWP_NOACTIVATE, SWP_SHOWWINDOW, SW_HIDE, SW_SHOW, SW_SHOWNOACTIVATE,
    WM_HOTKEY, WS_CAPTION, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST,
};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
pub struct MonitorBounds {
    pub left: i32,
    pub top: i32,
    pub width: i32,
    pub height: i32,
    pub dpi: u32,
    pub primary: bool,
}

const MONITORINFOF_PRIMARY: u32 = 1;

fn hwnd(raw: isize) -> HWND {
    HWND(raw as *mut c_void)
}

fn monitor_info(m: HMONITOR) -> MONITORINFO {
    let mut info = MONITORINFO { cbSize: std::mem::size_of::<MONITORINFO>() as u32, ..Default::default() };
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
        if matches!(class.as_str(), "Progman" | "WorkerW" | "Shell_TrayWnd" | "Shell_SecondaryTrayWnd") {
            return Visibility::Normal;
        }
        let mut r = RECT::default();
        if GetWindowRect(fg, &mut r).is_err() {
            return Visibility::Normal;
        }
        let mon = monitor_rect(MonitorFromWindow(fg, MONITOR_DEFAULTTONEAREST));
        let primary = primary_rect();
        let on_primary = mon.left == primary.left && mon.top == primary.top;
        let covers = r.left <= mon.left && r.top <= mon.top && r.right >= mon.right && r.bottom >= mon.bottom;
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
        let overlaps = r.left < zone.right && r.right > zone.left && r.top < zone.bottom && r.bottom > zone.top;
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
        let attached = fg_tid != 0 && fg_tid != cur_tid && AttachThreadInput(cur_tid, fg_tid, true).as_bool();
        let _ = ShowWindow(h, SW_SHOW);
        let _ = BringWindowToTop(h);
        let _ = SetForegroundWindow(h);
        if attached {
            let _ = AttachThreadInput(cur_tid, fg_tid, false);
        }
    }
}

/// Listen for Ctrl+Shift+Space globally to toggle the Spotlight quick-command bar.
pub fn watch_command_hotkey<F: Fn() + Send + 'static>(on_trigger: F) {
    const HOTKEY_ID: i32 = 1;
    std::thread::spawn(move || unsafe {
        if RegisterHotKey(
            None,
            HOTKEY_ID,
            MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT,
            VK_SPACE.0 as u32,
        )
        .is_err()
        {
            eprintln!("could not register Ctrl+Shift+Space hotkey (may already be in use)");
            return;
        }
        let mut msg = MSG::default();
        while GetMessageW(&mut msg, None, 0, 0).as_bool() {
            if msg.message == WM_HOTKEY && msg.wParam.0 as i32 == HOTKEY_ID {
                on_trigger();
            }
        }
    });
}
