//! Die eigentlichen Windows-Hooks. Alles hier läuft im Hook-Thread, der Python nie anfasst.

use std::cell::RefCell;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{mpsc, Arc};
use std::thread::JoinHandle;
use std::time::Instant;

use windows::core::PCWSTR;
use windows::Win32::Foundation::{HWND, LPARAM, LRESULT, POINT, WPARAM};
use windows::Win32::System::Com::{CoCreateInstance, CoInitializeEx, CoUninitialize, CLSCTX_INPROC_SERVER, COINIT_APARTMENTTHREADED};
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::System::Threading::GetCurrentThreadId;
use windows::Win32::UI::Accessibility::{CUIAutomation, IUIAutomation, UIA_ListItemControlTypeId};
use windows::Win32::UI::Input::KeyboardAndMouse::{keybd_event, GetAsyncKeyState, KEYBD_EVENT_FLAGS, KEYEVENTF_KEYUP};
use windows::Win32::UI::WindowsAndMessaging::{
    CallNextHookEx, GetClassNameW, GetMessageW, GetParent, PeekMessageW, PostThreadMessageW, SetWindowsHookExW,
    UnhookWindowsHookEx, WindowFromPoint, HHOOK, KBDLLHOOKSTRUCT, MSG, MSLLHOOKSTRUCT, PM_NOREMOVE, WH_KEYBOARD_LL,
    WH_MOUSE_LL, WM_KEYDOWN, WM_KEYUP, WM_QUIT, WM_RBUTTONDOWN, WM_RBUTTONUP, WM_SYSKEYDOWN, WM_SYSKEYUP,
};

use crate::logic::{KeyAction, KeyState, MouseAction, MouseState, VK_DUMMY, VK_LWIN, VK_RWIN};
use crate::{EVENT_DESKTOP_RIGHT_CLICK, EVENT_LAUNCHER, EVENT_WIN_KEY_TAPPED, WM_NATIVE_EVENT};

const WM_PAUSE_MOUSE: u32 = 0x8000 + 0x51;
const LLKHF_INJECTED: u32 = 0x10;
/// Muss zu core/win_api.POPWIN_SYNTH_EXTRA_INFO passen: PopWins eigene Tastendrücke lässt der Hook durch.
const POPWIN_SYNTH_EXTRA_INFO: usize = 0x504F_5057;
const VK_SHIFT: i32 = 0x10;
const VK_CONTROL: i32 = 0x11;
const VK_ALT: i32 = 0x12;

pub struct Config {
    pub notify_thread: u32,
    pub desktop_menu: bool,
    pub override_win_s: bool,
    pub remap_win_key: bool,
    pub mouse_paused: bool,
}

static MOUSE_CALLS: AtomicU64 = AtomicU64::new(0);
static MOUSE_TOTAL_NS: AtomicU64 = AtomicU64::new(0);
static MOUSE_MAX_NS: AtomicU64 = AtomicU64::new(0);

pub fn mouse_stats() -> (u64, u64, u64) {
    (
        MOUSE_CALLS.load(Ordering::Relaxed),
        MOUSE_TOTAL_NS.load(Ordering::Relaxed),
        MOUSE_MAX_NS.load(Ordering::Relaxed),
    )
}

struct HookState {
    notify_thread: u32,
    keys: KeyState,
    mouse: MouseState,
    uia: Option<IUIAutomation>,
}

thread_local! {
    static STATE: RefCell<Option<HookState>> = const { RefCell::new(None) };
}

pub struct Runner {
    thread_id: u32,
    paused: Arc<AtomicBool>,
    handle: Option<JoinHandle<()>>,
}

impl Runner {
    pub fn start(config: Config) -> Result<Runner, String> {
        let paused = Arc::new(AtomicBool::new(config.mouse_paused));
        let thread_paused = paused.clone();
        let (ready_tx, ready_rx) = mpsc::channel::<Result<u32, String>>();
        let handle = std::thread::Builder::new()
            .name("popwin-hooks".into())
            .spawn(move || run(config, thread_paused, ready_tx))
            .map_err(|e| e.to_string())?;
        match ready_rx.recv() {
            Ok(Ok(thread_id)) => Ok(Runner { thread_id, paused, handle: Some(handle) }),
            Ok(Err(error)) => {
                let _ = handle.join();
                Err(error)
            }
            Err(_) => Err("Hook-Thread ist beim Start beendet worden".into()),
        }
    }

    pub fn pause_mouse(&self, paused: bool) {
        self.paused.store(paused, Ordering::SeqCst);
        unsafe {
            let _ = PostThreadMessageW(self.thread_id, WM_PAUSE_MOUSE, WPARAM(0), LPARAM(0));
        }
    }

    pub fn stop(mut self) {
        self.shutdown();
    }

    fn shutdown(&mut self) {
        if let Some(handle) = self.handle.take() {
            unsafe {
                let _ = PostThreadMessageW(self.thread_id, WM_QUIT, WPARAM(0), LPARAM(0));
            }
            let _ = handle.join();
        }
    }
}

impl Drop for Runner {
    fn drop(&mut self) {
        self.shutdown();
    }
}

fn run(config: Config, paused: Arc<AtomicBool>, ready: mpsc::Sender<Result<u32, String>>) {
    unsafe {
        let thread_id = GetCurrentThreadId();
        // Nachrichtenschlange anlegen, bevor jemand PostThreadMessage schickt.
        let mut msg = MSG::default();
        let _ = PeekMessageW(&mut msg, None, 0, 0, PM_NOREMOVE);

        let mut com = false;
        let mut uia = None;
        if config.desktop_menu {
            com = CoInitializeEx(None, COINIT_APARTMENTTHREADED).is_ok();
            uia = CoCreateInstance::<_, IUIAutomation>(&CUIAutomation, None, CLSCTX_INPROC_SERVER).ok();
        }
        STATE.with(|state| {
            *state.borrow_mut() = Some(HookState {
                notify_thread: config.notify_thread,
                keys: KeyState::new(config.override_win_s, config.remap_win_key),
                mouse: MouseState::default(),
                uia,
            });
        });

        let module = GetModuleHandleW(PCWSTR::null()).ok();
        let instance = module.map(|m| windows::Win32::Foundation::HINSTANCE(m.0));
        let mut key_hook: Option<HHOOK> = None;
        if config.override_win_s || config.remap_win_key {
            match SetWindowsHookExW(WH_KEYBOARD_LL, Some(on_key), instance, 0) {
                Ok(hook) => key_hook = Some(hook),
                Err(error) => {
                    let _ = ready.send(Err(format!("Tastatur-Hook: {error}")));
                    cleanup(None, None, com);
                    return;
                }
            }
        }
        let mut mouse_hook: Option<HHOOK> = None;
        let set_mouse = |mouse_hook: &mut Option<HHOOK>, on: bool| {
            if on && mouse_hook.is_none() {
                *mouse_hook = SetWindowsHookExW(WH_MOUSE_LL, Some(on_mouse), instance, 0).ok();
            } else if !on {
                if let Some(hook) = mouse_hook.take() {
                    let _ = UnhookWindowsHookEx(hook);
                    STATE.with(|state| {
                        if let Ok(mut state) = state.try_borrow_mut() {
                            if let Some(state) = state.as_mut() {
                                state.mouse.reset();
                            }
                        }
                    });
                }
            }
        };
        if config.desktop_menu {
            set_mouse(&mut mouse_hook, !paused.load(Ordering::SeqCst));
        }
        let _ = ready.send(Ok(thread_id));

        while GetMessageW(&mut msg, None, 0, 0).0 > 0 {
            if msg.message == WM_PAUSE_MOUSE && config.desktop_menu {
                // der neueste Stand zählt, nicht die Reihenfolge der Meldungen
                set_mouse(&mut mouse_hook, !paused.load(Ordering::SeqCst));
            }
        }
        cleanup(mouse_hook, key_hook, com);
    }
}

unsafe fn cleanup(mouse_hook: Option<HHOOK>, key_hook: Option<HHOOK>, com: bool) {
    for hook in [mouse_hook, key_hook].into_iter().flatten() {
        let _ = UnhookWindowsHookEx(hook);
    }
    // COM-Objekte gehören diesem Thread und werden hier freigegeben.
    STATE.with(|state| {
        if let Ok(mut state) = state.try_borrow_mut() {
            *state = None;
        }
    });
    if com {
        CoUninitialize();
    }
}

fn notify(thread: u32, event: usize) {
    unsafe {
        let _ = PostThreadMessageW(thread, WM_NATIVE_EVENT, WPARAM(event), LPARAM(0));
    }
}

fn send_dummy_key() {
    // wie core.win_api.send_keys(VK_DUMMY): neutraler Tastendruck, damit Windows kein Startmenü öffnet
    unsafe {
        keybd_event(VK_DUMMY as u8, 0, KEYBD_EVENT_FLAGS(0), 0);
        keybd_event(VK_DUMMY as u8, 0, KEYEVENTF_KEYUP, 0);
    }
}

fn key_down(vk: i32) -> bool {
    unsafe { (GetAsyncKeyState(vk) as u16 & 0x8000) != 0 }
}

fn class_name(hwnd: HWND) -> String {
    let mut buffer = [0u16; 64];
    let len = unsafe { GetClassNameW(hwnd, &mut buffer) };
    String::from_utf16_lossy(&buffer[..len.max(0) as usize])
}

/// Trifft auf die Desktop-Symbolfläche zu, auch wenn Wallpaper Engine läuft (wie win_api.is_desktop_window).
fn is_desktop_window(mut hwnd: HWND) -> bool {
    while !hwnd.is_invalid() {
        let name = class_name(hwnd);
        if name == "Progman" || name == "WorkerW" {
            return true;
        }
        if name != "SysListView32" && name != "SHELLDLL_DefView" {
            return false;
        }
        hwnd = match unsafe { GetParent(hwnd) } {
            Ok(parent) => parent,
            Err(_) => return false,
        };
    }
    false
}

/// Nur freie Fläche gehört uns; auf einem Symbol bleibt das Windows-Menü.
fn empty_desktop_at(point: POINT, uia: Option<IUIAutomation>) -> bool {
    if !is_desktop_window(unsafe { WindowFromPoint(point) }) {
        return false;
    }
    let Some(uia) = uia else { return false };
    match unsafe { uia.ElementFromPoint(point) } {
        Ok(element) => match unsafe { element.CurrentControlType() } {
            Ok(kind) => kind != UIA_ListItemControlTypeId,
            Err(_) => false,
        },
        Err(_) => false,
    }
}

unsafe extern "system" fn on_mouse(code: i32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    let started = Instant::now();
    let mut result = None;
    if code == 0 {
        let message = wparam.0 as u32;
        if message == WM_RBUTTONDOWN {
            let info = &*(lparam.0 as *const MSLLHOOKSTRUCT);
            // UIA kann Nachrichten pumpen und den Hook erneut betreten: Zustand nicht währenddessen ausleihen.
            let uia = STATE.with(|s| s.try_borrow().ok().and_then(|s| s.as_ref().and_then(|s| s.uia.clone())));
            let empty = empty_desktop_at(info.pt, uia);
            STATE.with(|s| {
                if let Ok(mut s) = s.try_borrow_mut() {
                    if let Some(s) = s.as_mut() {
                        if s.mouse.right_down(|| empty) == MouseAction::Swallow {
                            result = Some(LRESULT(1));
                        }
                    }
                }
            });
        } else if message == WM_RBUTTONUP {
            STATE.with(|s| {
                if let Ok(mut s) = s.try_borrow_mut() {
                    if let Some(s) = s.as_mut() {
                        if s.mouse.right_up() == MouseAction::SwallowAndMenu {
                            notify(s.notify_thread, EVENT_DESKTOP_RIGHT_CLICK);
                            result = Some(LRESULT(1));
                        }
                    }
                }
            });
        }
    }
    let result = result.unwrap_or_else(|| CallNextHookEx(None, code, wparam, lparam));
    let spent = started.elapsed().as_nanos() as u64;
    MOUSE_CALLS.fetch_add(1, Ordering::Relaxed);
    MOUSE_TOTAL_NS.fetch_add(spent, Ordering::Relaxed);
    MOUSE_MAX_NS.fetch_max(spent, Ordering::Relaxed);
    result
}

unsafe extern "system" fn on_key(code: i32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    if code == 0 {
        let info = &*(lparam.0 as *const KBDLLHOOKSTRUCT);
        let ours = (info.flags.0 & LLKHF_INJECTED) != 0 && info.dwExtraInfo == POPWIN_SYNTH_EXTRA_INFO;
        let message = wparam.0 as u32;
        let down = message == WM_KEYDOWN || message == WM_SYSKEYDOWN;
        let up = message == WM_KEYUP || message == WM_SYSKEYUP;
        if !ours && (down || up) {
            let mut action = KeyAction::Pass;
            let mut thread = 0;
            STATE.with(|s| {
                if let Ok(mut s) = s.try_borrow_mut() {
                    if let Some(s) = s.as_mut() {
                        thread = s.notify_thread;
                        action = s.keys.on_key(
                            down,
                            info.vkCode,
                            || key_down(VK_LWIN as i32) || key_down(VK_RWIN as i32),
                            || key_down(VK_SHIFT) || key_down(VK_CONTROL) || key_down(VK_ALT),
                        );
                    }
                }
            });
            match action {
                KeyAction::Launcher => {
                    send_dummy_key();
                    notify(thread, EVENT_LAUNCHER);
                    return LRESULT(1);
                }
                KeyAction::WinTapped => {
                    send_dummy_key();
                    notify(thread, EVENT_WIN_KEY_TAPPED);
                }
                KeyAction::Pass => {}
            }
        }
    }
    CallNextHookEx(None, code, wparam, lparam)
}
