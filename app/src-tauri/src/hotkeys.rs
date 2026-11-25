//! Cross-platform global hotkey parser, validator, and status types.
//!
//! Translates human-readable shortcuts like `Ctrl+Alt+Space` or `Ctrl+Shift+Backspace`
//! into Win32 modifier bits + virtual key codes, and produces canonical display strings.

use serde::Serialize;

pub const DEFAULT_COMMAND_HOTKEY: &str = "Ctrl+Alt+Space";
pub const DEFAULT_PANIC_HOTKEY: &str = "";

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct HotkeySpec {
    pub ctrl: bool,
    pub alt: bool,
    pub shift: bool,
    pub win: bool,
    pub vk: u32,
    pub canonical: String,
}

#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize)]
pub struct HotkeySlotStatus {
    pub configured: String,
    pub active: bool,
    pub error: Option<String>,
}

#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize)]
pub struct HotkeyStatus {
    pub command: HotkeySlotStatus,
    pub panic: HotkeySlotStatus,
}

/// Parse a human-readable hotkey string into a validated `HotkeySpec`.
///
/// Returns `Ok(None)` when disabled (`""`, `"none"`, `"off"`, or `"esc esc"` /
/// `"double esc"` when `allow_double_esc` is true).
pub fn parse_hotkey(raw: &str, allow_double_esc: bool) -> Result<Option<HotkeySpec>, String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Ok(None);
    }
    let lowered = trimmed.to_ascii_lowercase();
    if matches!(lowered.as_str(), "none" | "off" | "disabled") {
        return Ok(None);
    }
    if allow_double_esc
        && matches!(
            lowered.as_str(),
            "esc esc" | "escape escape" | "double esc" | "double-esc" | "double_esc"
        )
    {
        return Ok(None);
    }

    let mut ctrl = false;
    let mut alt = false;
    let mut shift = false;
    let mut win = false;
    let mut main_key: Option<(u32, String, bool)> = None; // (vk, display_name, allow_unmodified)

    for part in trimmed.split('+') {
        let token = part.trim();
        if token.is_empty() {
            return Err(format!("Invalid shortcut \"{trimmed}\": empty key segment."));
        }
        let lower = token.to_ascii_lowercase();
        match lower.as_str() {
            "ctrl" | "control" => ctrl = true,
            "alt" | "option" => alt = true,
            "shift" => shift = true,
            "win" | "windows" | "super" | "meta" | "cmd" | "command" => win = true,
            _ => {
                if main_key.is_some() {
                    return Err(format!(
                        "Invalid shortcut \"{trimmed}\": only one main key is allowed."
                    ));
                }
                let parsed = parse_main_key(&lower).ok_or_else(|| {
                    format!(
                        "Unsupported key \"{token}\" in shortcut \"{trimmed}\". Use A-Z, 0-9, F1-F24, Space, Esc, Backspace, Tab, Enter, Pause, etc."
                    )
                })?;
                main_key = Some(parsed);
            }
        }
    }

    let (vk, key_name, allow_unmodified) = main_key.ok_or_else(|| {
        format!(
            "Invalid shortcut \"{trimmed}\": include a main key (for example, Ctrl+Alt+Space)."
        )
    })?;

    let has_modifier = ctrl || alt || shift || win;
    if !has_modifier && !allow_unmodified {
        return Err(format!(
            "Shortcut \"{key_name}\" must include at least one modifier (Ctrl, Alt, Shift, or Win) so it does not block normal typing."
        ));
    }

    let mut parts: Vec<&str> = Vec::with_capacity(5);
    if ctrl {
        parts.push("Ctrl");
    }
    if alt {
        parts.push("Alt");
    }
    if shift {
        parts.push("Shift");
    }
    if win {
        parts.push("Win");
    }
    parts.push(&key_name);

    Ok(Some(HotkeySpec {
        ctrl,
        alt,
        shift,
        win,
        vk,
        canonical: parts.join("+"),
    }))
}

/// Parse and cross-validate the Spotlight command and Panic hotkeys together.
pub fn parse_hotkey_pair(
    command_raw: &str,
    panic_raw: &str,
) -> Result<(Option<HotkeySpec>, Option<HotkeySpec>), String> {
    let command = parse_hotkey(command_raw, false)?;
    let panic = parse_hotkey(panic_raw, true)?;
    if let (Some(c), Some(p)) = (&command, &panic) {
        if c.ctrl == p.ctrl && c.alt == p.alt && c.shift == p.shift && c.win == p.win && c.vk == p.vk
        {
            return Err(format!(
                "Spotlight and Panic shortcuts cannot both be {}.",
                c.canonical
            ));
        }
    }
    Ok((command, panic))
}

fn parse_main_key(lower: &str) -> Option<(u32, String, bool)> {
    // Single ASCII letter A-Z
    if lower.len() == 1 {
        let b = lower.as_bytes()[0];
        if b.is_ascii_lowercase() {
            let upper = (b - b'a' + b'A') as char;
            return Some((upper as u32, upper.to_string(), false));
        }
        if b.is_ascii_digit() {
            let ch = b as char;
            return Some((b as u32, ch.to_string(), false));
        }
    }

    // Function keys F1-F24 (allowed without modifiers)
    if let Some(rest) = lower.strip_prefix('f') {
        if let Ok(n) = rest.parse::<u32>() {
            if (1..=24).contains(&n) {
                return Some((0x70 + (n - 1), format!("F{n}"), true));
            }
        }
    }

    let (vk, name, allow_unmodified) = match lower {
        "space" | "spacebar" => (0x20, "Space", false),
        "esc" | "escape" => (0x1B, "Esc", false),
        "tab" => (0x09, "Tab", false),
        "enter" | "return" => (0x0D, "Enter", false),
        "backspace" | "back" => (0x08, "Backspace", false),
        "delete" | "del" => (0x2E, "Delete", false),
        "insert" | "ins" => (0x2D, "Insert", false),
        "home" => (0x24, "Home", false),
        "end" => (0x23, "End", false),
        "pageup" | "pgup" => (0x21, "PageUp", false),
        "pagedown" | "pgdn" => (0x22, "PageDown", false),
        "up" | "arrowup" => (0x26, "Up", false),
        "down" | "arrowdown" => (0x28, "Down", false),
        "left" | "arrowleft" => (0x25, "Left", false),
        "right" | "arrowright" => (0x27, "Right", false),
        "pause" | "break" => (0x13, "Pause", true),
        "scrolllock" | "scroll_lock" => (0x91, "ScrollLock", true),
        "printscreen" | "prtsc" | "snapshot" => (0x2C, "PrintScreen", true),
        "`" | "backquote" | "grave" | "tilde" => (0xC0, "`", false),
        "-" | "minus" => (0xBD, "-", false),
        "=" | "equal" | "equals" => (0xBB, "=", false),
        "[" | "bracketleft" => (0xDB, "[", false),
        "]" | "bracketright" => (0xDD, "]", false),
        "\\" | "backslash" => (0xDC, "\\", false),
        ";" | "semicolon" => (0xBA, ";", false),
        "'" | "quote" => (0xDE, "'", false),
        "," | "comma" => (0xBC, ",", false),
        "." | "period" => (0xBE, ".", false),
        "/" | "slash" => (0xBF, "/", false),
        _ => return None,
    };

    Some((vk, name.to_string(), allow_unmodified))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_default_and_canonicalizes() {
        let spec = parse_hotkey("  control + alt + space ", false)
            .unwrap()
            .expect("expected hotkey");
        assert!(spec.ctrl && spec.alt && !spec.shift && !spec.win);
        assert_eq!(spec.vk, 0x20);
        assert_eq!(spec.canonical, "Ctrl+Alt+Space");

        let spec2 = parse_hotkey("shift+ctrl+k", false)
            .unwrap()
            .expect("expected hotkey");
        assert!(spec2.ctrl && spec2.shift && !spec2.alt);
        assert_eq!(spec2.vk, b'K' as u32);
        assert_eq!(spec2.canonical, "Ctrl+Shift+K");
    }

    #[test]
    fn allows_empty_and_double_esc_for_panic() {
        assert_eq!(parse_hotkey("", false).unwrap(), None);
        assert_eq!(parse_hotkey("off", false).unwrap(), None);
        assert_eq!(parse_hotkey("Esc Esc", true).unwrap(), None);
        assert_eq!(parse_hotkey("double-esc", true).unwrap(), None);
        assert!(parse_hotkey("Esc Esc", false).is_err());
    }

    #[test]
    fn allows_unmodified_function_and_pause_keys() {
        let f12 = parse_hotkey("f12", true).unwrap().unwrap();
        assert_eq!(f12.vk, 0x7B);
        assert_eq!(f12.canonical, "F12");

        let pause = parse_hotkey("Pause", true).unwrap().unwrap();
        assert_eq!(pause.vk, 0x13);
        assert_eq!(pause.canonical, "Pause");
    }

    #[test]
    fn rejects_invalid_and_unmodified_typing_keys() {
        assert!(parse_hotkey("Space", false).is_err());
        assert!(parse_hotkey("a", false).is_err());
        assert!(parse_hotkey("Ctrl+Shift", false).is_err());
        assert!(parse_hotkey("Ctrl+A+B", false).is_err());
        assert!(parse_hotkey("Ctrl+", false).is_err());
        assert!(parse_hotkey("Ctrl+NotAKey", false).is_err());
    }

    #[test]
    fn rejects_duplicate_command_and_panic_hotkeys() {
        let err = parse_hotkey_pair("Ctrl+Alt+Space", "alt+ctrl+space").unwrap_err();
        assert!(err.contains("cannot both be"));

        let (cmd, panic) = parse_hotkey_pair("Ctrl+Alt+Space", "Ctrl+Alt+Backspace").unwrap();
        assert_eq!(cmd.unwrap().canonical, "Ctrl+Alt+Space");
        assert_eq!(panic.unwrap().canonical, "Ctrl+Alt+Backspace");
    }
}
