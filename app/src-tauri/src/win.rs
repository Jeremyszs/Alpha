//! Win32 details: no-activate overlay styles, fullscreen detection, and tying
//! the agent process tree to our lifetime.

use std::ffi::c_void;
use std::os::windows::io::AsRawHandle;
use std::process::Child;
use std::time::Duration;

use serde::Serialize;
use tauri::{Emitter, WebviewWindow};
use windows::Win32::Foundation::{HANDLE, HWND, POINT, RECT};
use windows::Win32::Graphics::Gdi::{
    GetMonitorInfoW, MonitorFromPoint, MonitorFromWindow, MONITORINFO, MONITOR_DEFAULTTONEAREST,
    MONITOR_DEFAULTTOPRIMARY,
};
use windows::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
    SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
};
use windows::Win32::UI::HiDpi::GetDpiForWindow;
use windows::Win32::UI::Shell::{
    SHQueryUserNotificationState, QUNS_PRESENTATION_MODE, QUNS_RUNNING_D3D_FULL_SCREEN,
};
use windows::Win32::UI::WindowsAndMessaging::{
    GetClassNameW, GetForegroundWindow, GetWindowLongPtrW, GetWindowRect, SetWindowLongPtrW,
    SetWindowPos, ShowWindow, GWL_EXSTYLE, GWL_STYLE, HWND_TOPMOST, SWP_NOACTIVATE, SWP_SHOWWINDOW,
    SW_HIDE, SW_SHOWNOACTIVATE, WS_CAPTION, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST,
};

fn hwnd(raw: isize) -> HWND {
    HWND(raw as *mut c_void)
}

fn monitor_rect(m: windows::Win32::Graphics::Gdi::HMONITOR) -> RECT {
    let mut info = MONITORINFO { cbSize: std::mem::size_of::<MONITORINFO>() as u32, ..Default::default() };
    unsafe {
        let _ = GetMonitorInfoW(m, &mut info);
    }
    info.rcMonitor
}

fn primary_rect() -> RECT {
    monitor_rect(unsafe { MonitorFromPoint(POINT { x: 0, y: 0 }, MONITOR_DEFAULTTOPRIMARY) })
}

/// Never take focus, stay out of Alt+Tab, sit above everything, and cover the
/// primary monitor. Tauri already made the window click-through.
pub fn make_overlay(raw: isize) {
    let h = hwnd(raw);
    unsafe {
        let ex = GetWindowLongPtrW(h, GWL_EXSTYLE);
        let add = (WS_EX_NOACTIVATE.0 | WS_EX_TOOLWINDOW.0 | WS_EX_TOPMOST.0) as isize;
        SetWindowLongPtrW(h, GWL_EXSTYLE, ex | add);
        show(raw);
    }
}

fn show(raw: isize) {
    let h = hwnd(raw);
    let r = primary_rect();
    unsafe {
        let _ = ShowWindow(h, SW_SHOWNOACTIVATE);
        // One pixel short of the monitor so Windows never mistakes the overlay
        // itself for a fullscreen app.
        let _ = SetWindowPos(
            h,
            Some(HWND_TOPMOST),
            r.left,
            r.top,
            r.right - r.left,
            r.bottom - r.top - 1,
            SWP_NOACTIVATE | SWP_SHOWWINDOW,
        );
    }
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
