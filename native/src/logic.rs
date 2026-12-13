//! Reine Entscheidungslogik der Hooks, ohne Windows-Aufrufe, damit sie überall testbar ist.
//! Entspricht genau ShellHooks._on_key / _on_mouse in core/shell_hooks.py.
#![allow(dead_code)]

pub const VK_S: u32 = 0x53;
pub const VK_LWIN: u32 = 0x5B;
pub const VK_RWIN: u32 = 0x5C;
pub const VK_DUMMY: u32 = 0xE8;

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub enum KeyAction {
    /// Weiterreichen, nichts weiter tun.
    Pass,
    /// Win+S: neutralen Tastendruck senden, Launcher öffnen, Taste schlucken.
    Launcher,
    /// Win-Taste allein losgelassen: neutralen Tastendruck senden, PopWin-Startmenü, weiterreichen.
    WinTapped,
}

#[derive(Default)]
pub struct KeyState {
    pub override_win_s: bool,
    pub remap_win_key: bool,
    win_down: bool,
    win_alone: bool,
}

impl KeyState {
    pub fn new(override_win_s: bool, remap_win_key: bool) -> Self {
        KeyState { override_win_s, remap_win_key, ..Default::default() }
    }

    /// `win_held` und `other_modifier_held` werden nur bei Bedarf gefragt (GetAsyncKeyState).
    pub fn on_key(
        &mut self,
        down: bool,
        key: u32,
        win_held: impl FnOnce() -> bool,
        other_modifier_held: impl FnOnce() -> bool,
    ) -> KeyAction {
        let is_win = key == VK_LWIN || key == VK_RWIN;
        if down {
            if is_win {
                if !self.win_down {
                    // gehaltene Tasten wiederholen sich
                    self.win_down = true;
                    self.win_alone = true;
                }
            } else if self.win_down && !win_held() {
                // Das Loslassen kam nie an (z. B. Win+L); sonst wäre danach jedes S ein Win+S.
                self.win_down = false;
                self.win_alone = false;
            } else if self.win_down && key != VK_DUMMY {
                self.win_alone = false; // Win+D und Co. gehören Windows
                // Nur das reine Win+S: Win+Umschalt+S ist das Screenshot-Werkzeug von Windows.
                if key == VK_S && self.override_win_s && !other_modifier_held() {
                    return KeyAction::Launcher;
                }
            }
        } else if is_win && self.win_down {
            self.win_down = false;
            if self.win_alone && self.remap_win_key {
                return KeyAction::WinTapped;
            }
        }
        KeyAction::Pass
    }
}

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub enum MouseAction {
    Pass,
    /// Rechtsklick auf freiem Desktop: schlucken.
    Swallow,
    /// Loslassen dazu: schlucken und PopWins Desktop-Menü öffnen.
    SwallowAndMenu,
}

#[derive(Default)]
pub struct MouseState {
    swallow_up: bool,
}

impl MouseState {
    pub fn right_down(&mut self, empty_desktop: impl FnOnce() -> bool) -> MouseAction {
        self.swallow_up = empty_desktop();
        if self.swallow_up {
            MouseAction::Swallow
        } else {
            MouseAction::Pass
        }
    }

    pub fn right_up(&mut self) -> MouseAction {
        if self.swallow_up {
            self.swallow_up = false;
            MouseAction::SwallowAndMenu
        } else {
            MouseAction::Pass
        }
    }

    /// Ein halber Rechtsklick darf nach einer Pause (Spiel) nicht hängen bleiben.
    pub fn reset(&mut self) {
        self.swallow_up = false;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn press(s: &mut KeyState, down: bool, key: u32, win_held: bool, other: bool) -> KeyAction {
        s.on_key(down, key, || win_held, || other)
    }

    #[test]
    fn win_s_opens_launcher() {
        let mut s = KeyState::new(true, false);
        assert_eq!(press(&mut s, true, VK_LWIN, true, false), KeyAction::Pass);
        assert_eq!(press(&mut s, true, VK_S, true, false), KeyAction::Launcher);
        assert_eq!(press(&mut s, false, VK_LWIN, false, false), KeyAction::Pass);
    }

    #[test]
    fn win_shift_s_stays_with_windows() {
        let mut s = KeyState::new(true, true);
        press(&mut s, true, VK_LWIN, true, false);
        assert_eq!(press(&mut s, true, VK_S, true, true), KeyAction::Pass);
        // keine Win-allein-Meldung nach einer Kombination
        assert_eq!(press(&mut s, false, VK_LWIN, false, false), KeyAction::Pass);
    }

    #[test]
    fn win_s_off_passes() {
        let mut s = KeyState::new(false, false);
        press(&mut s, true, VK_LWIN, true, false);
        assert_eq!(press(&mut s, true, VK_S, true, false), KeyAction::Pass);
    }

    #[test]
    fn win_alone_tapped() {
        let mut s = KeyState::new(false, true);
        press(&mut s, true, VK_RWIN, true, false);
        press(&mut s, true, VK_RWIN, true, false); // Wiederholung
        assert_eq!(press(&mut s, false, VK_RWIN, false, false), KeyAction::WinTapped);
        // ohne Umleitung nichts
        let mut s = KeyState::new(false, false);
        press(&mut s, true, VK_LWIN, true, false);
        assert_eq!(press(&mut s, false, VK_LWIN, false, false), KeyAction::Pass);
    }

    #[test]
    fn dummy_key_keeps_win_alone() {
        let mut s = KeyState::new(false, true);
        press(&mut s, true, VK_LWIN, true, false);
        press(&mut s, true, VK_DUMMY, true, false);
        assert_eq!(press(&mut s, false, VK_LWIN, false, false), KeyAction::WinTapped);
    }

    #[test]
    fn lost_win_release_does_not_stick() {
        // Win+L: das Loslassen kommt nie an, danach muss S wieder tippbar sein
        let mut s = KeyState::new(true, true);
        press(&mut s, true, VK_LWIN, true, false);
        assert_eq!(press(&mut s, true, VK_S, false, false), KeyAction::Pass);
        assert_eq!(press(&mut s, true, VK_S, false, false), KeyAction::Pass);
    }

    #[test]
    fn right_click_on_desktop() {
        let mut m = MouseState::default();
        assert_eq!(m.right_down(|| true), MouseAction::Swallow);
        assert_eq!(m.right_up(), MouseAction::SwallowAndMenu);
        assert_eq!(m.right_up(), MouseAction::Pass);
        assert_eq!(m.right_down(|| false), MouseAction::Pass);
        assert_eq!(m.right_up(), MouseAction::Pass);
        m.right_down(|| true);
        m.reset();
        assert_eq!(m.right_up(), MouseAction::Pass);
    }
}
