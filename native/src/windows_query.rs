//! Fenster-Abfragen, die PopWin mehrmals pro Sekunde braucht (Taskbar, Vollbild-Wächter).
//! In Python kostet jedes Fenster einen Rückruf aus EnumWindows plus fünf bis zehn ctypes-Aufrufe;
//! hier läuft der ganze Durchlauf in einem Stück ohne Python.

use windows::core::BOOL;
use windows::Win32::Foundation::{HWND, LPARAM, RECT};
use windows::Win32::Graphics::Dwm::{DwmGetWindowAttribute, DWMWA_CLOAKED};
use windows::Win32::UI::WindowsAndMessaging::{
    EnumWindows, GetClassNameW, GetWindow, GetWindowLongPtrW, GetWindowRect, GetWindowTextLengthW, GetWindowTextW,
    GetWindowThreadProcessId, IsIconic, IsWindowVisible, IsZoomed, GWL_EXSTYLE, GW_OWNER,
};

const WS_EX_TOOLWINDOW: isize = 0x80;
const WS_EX_APPWINDOW: isize = 0x40000;
const WS_EX_NOACTIVATE: isize = 0x0800_0000;
const WS_EX_LAYERED: isize = 0x80000;
const WS_EX_TRANSPARENT: isize = 0x20;

fn all_windows() -> Vec<HWND> {
    unsafe extern "system" fn collect(hwnd: HWND, lparam: LPARAM) -> BOOL {
        let list = &mut *(lparam.0 as *mut Vec<HWND>);
        list.push(hwnd);
        BOOL(1)
    }
    let mut list: Vec<HWND> = Vec::with_capacity(512);
    unsafe {
        let _ = EnumWindows(Some(collect), LPARAM(&mut list as *mut Vec<HWND> as isize));
    }
    list
}

pub fn rect(hwnd: HWND) -> (i32, i32, i32, i32) {
    let mut r = RECT::default();
    unsafe {
        let _ = GetWindowRect(hwnd, &mut r);
    }
    (r.left, r.top, r.right, r.bottom)
}

fn cloaked(hwnd: HWND) -> bool {
    let mut value: i32 = 0;
    unsafe {
        let _ = DwmGetWindowAttribute(
            hwnd,
            DWMWA_CLOAKED,
            &mut value as *mut i32 as *mut _,
            std::mem::size_of::<i32>() as u32,
        );
    }
    value != 0
}

fn ex_style(hwnd: HWND) -> isize {
    unsafe { GetWindowLongPtrW(hwnd, GWL_EXSTYLE) as isize }
}

pub fn pid(hwnd: HWND) -> u32 {
    let mut pid = 0u32;
    unsafe {
        GetWindowThreadProcessId(hwnd, Some(&mut pid));
    }
    pid
}

pub fn class_name(hwnd: HWND) -> String {
    let mut buffer = [0u16; 128];
    let len = unsafe { GetClassNameW(hwnd, &mut buffer) };
    String::from_utf16_lossy(&buffer[..len.max(0) as usize])
}

pub fn title(hwnd: HWND) -> String {
    unsafe {
        let len = GetWindowTextLengthW(hwnd);
        if len <= 0 {
            return String::new();
        }
        let mut buffer = vec![0u16; len as usize + 1];
        let got = GetWindowTextW(hwnd, &mut buffer);
        String::from_utf16_lossy(&buffer[..got.max(0) as usize])
    }
}

/// Dieselben Regeln wie win_api._is_task_window (und die Windows-Taskleiste).
pub fn is_task_window(hwnd: HWND) -> bool {
    unsafe {
        if !IsWindowVisible(hwnd).as_bool() || cloaked(hwnd) {
            return false;
        }
        if GetWindowTextLengthW(hwnd) == 0 {
            let (l, t, r, b) = rect(hwnd);
            if r - l < 2 || b - t < 2 {
                return false;
            }
        }
        let ex = ex_style(hwnd);
        if ex & WS_EX_APPWINDOW != 0 {
            return true;
        }
        if ex & (WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE) != 0 {
            return false;
        }
        match GetWindow(hwnd, GW_OWNER) {
            Ok(owner) => owner.is_invalid(),
            Err(_) => true,
        }
    }
}

fn is_overlay(hwnd: HWND) -> bool {
    let ex = ex_style(hwnd);
    ex & WS_EX_LAYERED != 0 && ex & WS_EX_TRANSPARENT != 0
}

/// (hwnd, pid, Titel) aller Fenster, die die Taskleiste zeigen würde, von oben nach unten.
pub fn task_windows() -> Vec<(isize, u32, String)> {
    all_windows()
        .into_iter()
        .filter(|&hwnd| is_task_window(hwnd))
        .map(|hwnd| (hwnd.0 as isize, pid(hwnd), title(hwnd)))
        .collect()
}

pub type Candidate = (isize, u32, (i32, i32, i32, i32), bool, String);

/// Fenster, die als Vollbild in Frage kommen, von oben nach unten (wie die Rückrufe in win_api.top_windows):
/// sichtbar, nicht abgelegt, Taskleisten-Fenster, kein Overlay, nicht PopWin selbst, nicht Desktop oder Taskleiste.
/// (hwnd, pid, Rechteck, maximiert, Klassenname)
pub fn fullscreen_candidates(own_pid: u32) -> Vec<Candidate> {
    let mut out = Vec::new();
    for hwnd in all_windows() {
        unsafe {
            if !IsWindowVisible(hwnd).as_bool() || IsIconic(hwnd).as_bool() {
                continue;
            }
        }
        let window_pid = pid(hwnd);
        if window_pid == own_pid {
            continue;
        }
        let class = class_name(hwnd);
        if matches!(class.as_str(), "Progman" | "WorkerW" | "Shell_TrayWnd" | "Shell_SecondaryTrayWnd") {
            continue;
        }
        if !is_task_window(hwnd) || is_overlay(hwnd) {
            continue;
        }
        let zoomed = unsafe { IsZoomed(hwnd).as_bool() };
        out.push((hwnd.0 as isize, window_pid, rect(hwnd), zoomed, class));
    }
    out
}
