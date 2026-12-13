//! PopWin native: die zeitkritischen Teile von PopWin in Rust.
//!
//! Bisher: die globalen Low-Level-Hooks für Maus und Tastatur (Ersatz für den Python-Teil in
//! core/shell_hooks.py). Windows ruft diese Hooks für JEDE Mausbewegung und JEDEN Tastendruck im
//! ganzen System auf und wartet auf die Antwort. In Python muss jeder Aufruf erst den GIL
//! bekommen; ist die Oberfläche gerade beschäftigt, wartet die Maus mit. Hier laufen die Hooks in
//! einem eigenen Rust-Thread, der Python nie anfasst. PopWin erfährt nur von den seltenen
//! Ereignissen, die es braucht (Rechtsklick auf den Desktop, Win+S, Win-Taste allein), und zwar
//! als Thread-Nachricht an den Python-Hook-Thread.

mod logic;

use pyo3::prelude::*;

#[cfg(windows)]
mod hooks;
#[cfg(windows)]
mod windows_query;

/// Nachricht an den Python-Thread: wParam = Ereignis (siehe EVENT_*).
pub const WM_NATIVE_EVENT: u32 = 0x8000 + 0x52;
pub const EVENT_DESKTOP_RIGHT_CLICK: usize = 1;
pub const EVENT_LAUNCHER: usize = 2;
pub const EVENT_WIN_KEY_TAPPED: usize = 3;

/// Globale Maus- und Tastatur-Hooks in einem eigenen Thread.
#[pyclass(module = "popwin_native")]
struct InputHooks {
    #[cfg(windows)]
    inner: Option<hooks::Runner>,
    notify_thread: u32,
    desktop_menu: bool,
    override_win_s: bool,
    remap_win_key: bool,
    mouse_paused: bool,
}

#[pymethods]
impl InputHooks {
    /// notify_thread: Thread-ID, die die Ereignisse als WM_NATIVE_EVENT bekommt.
    #[new]
    #[pyo3(signature = (notify_thread, desktop_menu, override_win_s, remap_win_key, mouse_paused=false))]
    fn new(notify_thread: u32, desktop_menu: bool, override_win_s: bool, remap_win_key: bool, mouse_paused: bool) -> Self {
        InputHooks {
            #[cfg(windows)]
            inner: None,
            notify_thread,
            desktop_menu,
            override_win_s,
            remap_win_key,
            mouse_paused,
        }
    }

    /// Startet den Hook-Thread. Kehrt zurück, sobald die Hooks gesetzt sind.
    fn start(&mut self, py: Python<'_>) -> PyResult<()> {
        #[cfg(windows)]
        {
            if self.inner.is_some() {
                return Ok(());
            }
            let config = hooks::Config {
                notify_thread: self.notify_thread,
                desktop_menu: self.desktop_menu,
                override_win_s: self.override_win_s,
                remap_win_key: self.remap_win_key,
                mouse_paused: self.mouse_paused,
            };
            let runner = py.detach(|| hooks::Runner::start(config));
            self.inner = Some(runner.map_err(pyo3::exceptions::PyOSError::new_err)?);
            Ok(())
        }
        #[cfg(not(windows))]
        {
            let _ = py;
            Err(pyo3::exceptions::PyOSError::new_err("popwin_native läuft nur unter Windows"))
        }
    }

    /// Maus-Hook weg (true) oder wieder an (false), z. B. solange ein Vollbild-Spiel den Fokus hat.
    fn pause_mouse(&mut self, paused: bool) {
        self.mouse_paused = paused;
        #[cfg(windows)]
        if let Some(runner) = &self.inner {
            runner.pause_mouse(paused);
        }
    }

    /// Hooks entfernen und den Thread beenden.
    fn stop(&mut self, py: Python<'_>) {
        #[cfg(windows)]
        if let Some(runner) = self.inner.take() {
            py.detach(move || runner.stop());
        }
        let _ = py;
    }

    /// (Aufrufe Maus-Hook, Gesamtzeit in ns, längster Aufruf in ns) seit dem Start; zum Vergleich mit Python.
    fn mouse_stats(&self) -> (u64, u64, u64) {
        #[cfg(windows)]
        {
            hooks::mouse_stats()
        }
        #[cfg(not(windows))]
        {
            (0, 0, 0)
        }
    }

    #[getter]
    fn running(&self) -> bool {
        #[cfg(windows)]
        {
            self.inner.is_some()
        }
        #[cfg(not(windows))]
        {
            false
        }
    }
}

impl Drop for InputHooks {
    fn drop(&mut self) {
        #[cfg(windows)]
        if let Some(runner) = self.inner.take() {
            runner.stop();
        }
    }
}

/// (hwnd, pid, Titel) aller Fenster, die die Taskleiste zeigen würde (wie win_api._is_task_window).
#[pyfunction]
fn task_windows(py: Python<'_>) -> Vec<(isize, u32, String)> {
    #[cfg(windows)]
    {
        py.detach(windows_query::task_windows)
    }
    #[cfg(not(windows))]
    {
        let _ = py;
        Vec::new()
    }
}

/// Vollbild-Kandidaten von oben nach unten: (hwnd, pid, (l, t, r, b), maximiert, Klasse).
#[pyfunction]
fn fullscreen_candidates(py: Python<'_>, own_pid: u32) -> Vec<(isize, u32, (i32, i32, i32, i32), bool, String)> {
    #[cfg(windows)]
    {
        py.detach(|| windows_query::fullscreen_candidates(own_pid))
    }
    #[cfg(not(windows))]
    {
        let _ = (py, own_pid);
        Vec::new()
    }
}

#[pymodule]
fn popwin_native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<InputHooks>()?;
    m.add_function(wrap_pyfunction!(task_windows, m)?)?;
    m.add_function(wrap_pyfunction!(fullscreen_candidates, m)?)?;
    m.add("WM_NATIVE_EVENT", WM_NATIVE_EVENT)?;
    m.add("EVENT_DESKTOP_RIGHT_CLICK", EVENT_DESKTOP_RIGHT_CLICK)?;
    m.add("EVENT_LAUNCHER", EVENT_LAUNCHER)?;
    m.add("EVENT_WIN_KEY_TAPPED", EVENT_WIN_KEY_TAPPED)?;
    m.add("__version__", env!("CARGO_PKG_VERSION"))?;
    Ok(())
}
