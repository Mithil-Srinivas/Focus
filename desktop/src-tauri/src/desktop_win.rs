//! Native Windows desktop-layer integration (Win32).
//!
//! Keeps the Focus widget truly anchored to the Windows desktop:
//! - Attached as an owned window of the shell desktop host (`SHELLDLL_DefView`'s parent:
//!   `Progman` or `WorkerW`), handling both Windows 10 and Windows 11 24H2+.
//! - Hidden from Taskbar and Alt+Tab via `WS_EX_TOOLWINDOW` in Desktop/Float modes.
//! - Subclasses `WndProc` to stay at `HWND_BOTTOM` (behind normal apps, above wallpaper)
//!   and ignore `Win+D` / Show Desktop offscreen moves & external hides.
//! - Applies crisp Windows 11 rounded corners via DWM.

use std::ffi::c_void;
use std::ptr::null_mut;
use std::sync::atomic::{AtomicBool, Ordering};

use windows_sys::core::{w, BOOL};
use windows_sys::Win32::Foundation::{HWND, LPARAM, LRESULT, WPARAM};
use windows_sys::Win32::Graphics::Dwm::{
    DwmSetWindowAttribute, DWMWCP_ROUND, DWMWA_WINDOW_CORNER_PREFERENCE,
};
use windows_sys::Win32::UI::Shell::{DefSubclassProc, SetWindowSubclass};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    EnumWindows, FindWindowExW, FindWindowW, GetWindowLongPtrW, SendMessageTimeoutW,
    SetWindowLongPtrW, SetWindowPos, GWL_EXSTYLE, GWLP_HWNDPARENT, HWND_BOTTOM, HWND_NOTOPMOST,
    HWND_TOPMOST, SC_MINIMIZE, SMTO_NORMAL, SWP_FRAMECHANGED, SWP_HIDEWINDOW, SWP_NOACTIVATE,
    SWP_NOMOVE, SWP_NOSIZE, SWP_NOZORDER, SWP_SHOWWINDOW, WINDOWPOS, WM_SYSCOMMAND,
    WM_WINDOWPOSCHANGING, WS_EX_APPWINDOW, WS_EX_TOOLWINDOW,
};

const SUBCLASS_ID: usize = 0xF0C0_5101;
const WM_SPAWN_WORKERW: u32 = 0x052C;

static DESKTOP_PINNED: AtomicBool = AtomicBool::new(false);
static ALLOW_HIDE: AtomicBool = AtomicBool::new(false);
static SUBCLASS_INSTALLED: AtomicBool = AtomicBool::new(false);

/// Set while our own code (tray icon / hide button) intentionally hides the window.
pub fn set_allow_hide(allowed: bool) {
    ALLOW_HIDE.store(allowed, Ordering::SeqCst);
}

unsafe extern "system" fn find_defview_parent_cb(hwnd: HWND, lparam: LPARAM) -> BOOL {
    let shell_view = FindWindowExW(hwnd, null_mut(), w!("SHELLDLL_DefView"), null_mut());
    if !shell_view.is_null() {
        *(lparam as *mut HWND) = hwnd;
        return 0; // Stop enumerating.
    }
    1
}

/// Locate the window that hosts the desktop icons (`SHELLDLL_DefView`),
/// supporting both Windows 10/11 23H2 (`WorkerW`) and Windows 11 24H2+ (`Progman`).
unsafe fn find_desktop_host() -> HWND {
    let progman = FindWindowW(w!("Progman"), null_mut());
    if progman.is_null() {
        return null_mut();
    }

    // Ensure the desktop shell layers are initialized.
    let mut _res: usize = 0;
    SendMessageTimeoutW(
        progman,
        WM_SPAWN_WORKERW,
        0,
        0,
        SMTO_NORMAL,
        1000,
        &mut _res,
    );

    // Check Progman directly first (common on Windows 11 24H2+).
    if !FindWindowExW(progman, null_mut(), w!("SHELLDLL_DefView"), null_mut()).is_null() {
        return progman;
    }

    // Otherwise scan top-level windows for the WorkerW containing SHELLDLL_DefView.
    let mut host: HWND = null_mut();
    EnumWindows(Some(find_defview_parent_cb), &mut host as *mut HWND as LPARAM);
    if !host.is_null() {
        host
    } else {
        progman
    }
}

unsafe extern "system" fn desktop_subclass_proc(
    hwnd: HWND,
    msg: u32,
    wparam: WPARAM,
    lparam: LPARAM,
    _uid_subclass: usize,
    _dw_ref_data: usize,
) -> LRESULT {
    if DESKTOP_PINNED.load(Ordering::SeqCst) {
        if msg == WM_WINDOWPOSCHANGING && lparam != 0 {
            let pos = &mut *(lparam as *mut WINDOWPOS);

            // Prevent Win+D / Show Desktop from moving the widget offscreen (-32000, -32000).
            if pos.x <= -30000 || pos.y <= -30000 {
                pos.flags |= SWP_NOMOVE | SWP_NOSIZE;
            }

            // Block external hide requests (e.g., Show Desktop) unless the user clicked Hide.
            if !ALLOW_HIDE.load(Ordering::SeqCst) && (pos.flags & SWP_HIDEWINDOW) != 0 {
                pos.flags &= !SWP_HIDEWINDOW;
            }

            // Always stay anchored behind normal app windows (above wallpaper),
            // but only enforce Z-order when Windows is actually attempting a Z-order change.
            // Stripping SWP_NOZORDER during pure drag moves causes WebView2 flicker/invisibility.
            if (pos.flags & SWP_NOZORDER) == 0 {
                pos.hwndInsertAfter = HWND_BOTTOM;
            }
        } else if msg == WM_SYSCOMMAND && (wparam & 0xFFF0) == SC_MINIMIZE as usize {
            // Ignore minimize commands while pinned to the desktop layer.
            return 0;
        }
    }

    DefSubclassProc(hwnd, msg, wparam, lparam)
}

unsafe fn ensure_subclass(hwnd: HWND) {
    if !SUBCLASS_INSTALLED.swap(true, Ordering::SeqCst) {
        let ok = SetWindowSubclass(hwnd, Some(desktop_subclass_proc), SUBCLASS_ID, 0);
        if ok == 0 {
            SUBCLASS_INSTALLED.store(false, Ordering::SeqCst);
        }
    }
}

unsafe fn apply_ex_style(hwnd: HWND, hide_from_taskbar_and_alttab: bool) {
    let mut style = GetWindowLongPtrW(hwnd, GWL_EXSTYLE);
    if hide_from_taskbar_and_alttab {
        style |= WS_EX_TOOLWINDOW as isize;
        style &= !(WS_EX_APPWINDOW as isize);
    } else {
        style &= !(WS_EX_TOOLWINDOW as isize);
        style |= WS_EX_APPWINDOW as isize;
    }
    SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style);
}

pub fn apply_rounded_corners(hwnd_raw: isize) {
    let hwnd = hwnd_raw as *mut c_void;
    let preference: i32 = DWMWCP_ROUND;
    unsafe {
        let _ = DwmSetWindowAttribute(
            hwnd,
            DWMWA_WINDOW_CORNER_PREFERENCE as u32,
            &preference as *const i32 as *const c_void,
            std::mem::size_of::<i32>() as u32,
        );
    }
}

/// Apply placement mode to the native Win32 window:
/// - `"desktop"`: pinned to desktop layer behind normal apps, survives Win+D, hidden from Taskbar/Alt+Tab.
/// - `"float"`: always on top of apps, hidden from Taskbar/Alt+Tab.
/// - `"expanded"`: normal desktop application window in Taskbar/Alt+Tab.
pub fn apply_placement_mode(hwnd_raw: isize, mode: &str) {
    let hwnd = hwnd_raw as *mut c_void;
    unsafe {
        ensure_subclass(hwnd);

        match mode {
            "desktop" => {
                ALLOW_HIDE.store(false, Ordering::SeqCst);
                let host = find_desktop_host();
                if !host.is_null() {
                    SetWindowLongPtrW(hwnd, GWLP_HWNDPARENT, host as isize);
                }
                apply_ex_style(hwnd, true);
                DESKTOP_PINNED.store(true, Ordering::SeqCst);
                SetWindowPos(
                    hwnd,
                    HWND_BOTTOM,
                    0,
                    0,
                    0,
                    0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED | SWP_SHOWWINDOW,
                );
            }
            "float" => {
                DESKTOP_PINNED.store(false, Ordering::SeqCst);
                ALLOW_HIDE.store(false, Ordering::SeqCst);
                SetWindowLongPtrW(hwnd, GWLP_HWNDPARENT, 0);
                apply_ex_style(hwnd, true);
                SetWindowPos(
                    hwnd,
                    HWND_TOPMOST,
                    0,
                    0,
                    0,
                    0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_FRAMECHANGED | SWP_SHOWWINDOW,
                );
            }
            _ => {
                // "expanded"
                DESKTOP_PINNED.store(false, Ordering::SeqCst);
                ALLOW_HIDE.store(false, Ordering::SeqCst);
                SetWindowLongPtrW(hwnd, GWLP_HWNDPARENT, 0);
                apply_ex_style(hwnd, false);
                SetWindowPos(
                    hwnd,
                    HWND_NOTOPMOST,
                    0,
                    0,
                    0,
                    0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_FRAMECHANGED | SWP_SHOWWINDOW,
                );
            }
        }
    }
}

/// Push the window back to the bottom of the Z-order without activating it.
pub fn send_to_desktop_bottom(hwnd_raw: isize) {
    if !DESKTOP_PINNED.load(Ordering::SeqCst) {
        return;
    }
    let hwnd = hwnd_raw as *mut c_void;
    unsafe {
        SetWindowPos(
            hwnd,
            HWND_BOTTOM,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
        );
    }
}
