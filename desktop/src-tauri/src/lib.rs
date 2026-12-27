use std::fs;
use std::path::PathBuf;
use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use tauri::{
    menu::{Menu, MenuItem, PredefinedMenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    Emitter, LogicalPosition, LogicalSize, Manager, PhysicalPosition, PhysicalSize, Position, Size,
    State, WebviewWindow, WindowEvent,
};

#[cfg(target_os = "windows")]
mod desktop_win;

const COMPACT_SIZE: (f64, f64) = (360.0, 560.0);
const EXPANDED_SIZE: (f64, f64) = (960.0, 680.0);
const DESKTOP_MARGIN: f64 = 24.0;

#[derive(Debug, Clone, Serialize, Deserialize)]
struct PersistedWindowState {
    mode: String, // "desktop" | "float" | "expanded"
    compact_x: Option<i32>,
    compact_y: Option<i32>,
    compact_w: Option<u32>,
    compact_h: Option<u32>,
}

impl Default for PersistedWindowState {
    fn default() -> Self {
        Self {
            mode: "desktop".to_string(),
            compact_x: None,
            compact_y: None,
            compact_w: None,
            compact_h: None,
        }
    }
}

struct AppWindowState {
    data: Mutex<PersistedWindowState>,
    last_saved: Mutex<Instant>,
}

fn state_file_path(app: &tauri::AppHandle) -> Option<PathBuf> {
    app.path().app_data_dir().ok().map(|dir| {
        let _ = fs::create_dir_all(&dir);
        dir.join("window_state.json")
    })
}

fn load_window_state(app: &tauri::AppHandle) -> PersistedWindowState {
    let Some(path) = state_file_path(app) else {
        return PersistedWindowState::default();
    };
    fs::read_to_string(path)
        .ok()
        .and_then(|s| serde_json::from_str(&s).ok())
        .unwrap_or_default()
}

fn save_window_state(app: &tauri::AppHandle, state: &PersistedWindowState) {
    if let Some(path) = state_file_path(app) {
        if let Ok(json) = serde_json::to_string_pretty(state) {
            let _ = fs::write(path, json);
        }
    }
}

fn save_window_state_debounced(app: &tauri::AppHandle, win_state: &AppWindowState, snapshot: &PersistedWindowState) {
    let should_save = win_state
        .last_saved
        .lock()
        .map(|mut last| {
            if last.elapsed() >= Duration::from_millis(450) {
                *last = Instant::now();
                true
            } else {
                false
            }
        })
        .unwrap_or(false);
    if should_save {
        save_window_state(app, snapshot);
    }
}

fn position_top_right(window: &WebviewWindow, width: f64, height: f64) {
    let _ = window.set_size(Size::Logical(LogicalSize::new(width, height)));
    if let Ok(Some(monitor)) = window.primary_monitor() {
        let scale = monitor.scale_factor();
        let area = monitor.work_area();
        let work_x = area.position.x as f64 / scale;
        let work_y = area.position.y as f64 / scale;
        let work_w = area.size.width as f64 / scale;
        let target_x = (work_x + work_w - width - DESKTOP_MARGIN).max(work_x);
        let target_y = work_y + DESKTOP_MARGIN;
        let _ = window.set_position(Position::Logical(LogicalPosition::new(target_x, target_y)));
    }
}

fn restore_compact_geometry(window: &WebviewWindow, saved: &PersistedWindowState) {
    if let (Some(x), Some(y), Some(w), Some(h)) =
        (saved.compact_x, saved.compact_y, saved.compact_w, saved.compact_h)
    {
        if w >= 280 && h >= 320 && x > -20000 && y > -20000 {
            let _ = window.set_size(Size::Physical(PhysicalSize::new(w, h)));
            let _ = window.set_position(Position::Physical(PhysicalPosition::new(x, y)));
            return;
        }
    }
    position_top_right(window, COMPACT_SIZE.0, COMPACT_SIZE.1);
}

fn hide_main_window(window: &WebviewWindow) {
    #[cfg(target_os = "windows")]
    desktop_win::set_allow_hide(true);
    let _ = window.hide();
    #[cfg(target_os = "windows")]
    desktop_win::set_allow_hide(false);
}

fn show_main_window(app: &tauri::AppHandle, focus: bool) {
    if let Some(window) = app.get_webview_window("main") {
        #[cfg(target_os = "windows")]
        desktop_win::set_allow_hide(false);

        let mode = app
            .try_state::<AppWindowState>()
            .and_then(|s| s.data.lock().ok().map(|g| g.mode.clone()))
            .unwrap_or_else(|| "desktop".to_string());

        let _ = window.show();
        if mode == "desktop" {
            #[cfg(target_os = "windows")]
            if let Ok(hwnd) = window.hwnd() {
                desktop_win::send_to_desktop_bottom(hwnd.0 as isize);
            }
            if focus {
                let _ = window.set_focus();
            }
        } else {
            let _ = window.unminimize();
            let _ = window.set_focus();
        }
    }
}

fn apply_mode_internal(app: &tauri::AppHandle, mode: &str) -> Result<(), String> {
    let window = app
        .get_webview_window("main")
        .ok_or_else(|| "Main window not found".to_string())?;

    let normalized = match mode {
        "float" => "float",
        "expanded" => "expanded",
        _ => "desktop",
    };

    let prev_state = {
        let state = app.state::<AppWindowState>();
        let mut guard = state.data.lock().map_err(|_| "State lock poisoned".to_string())?;
        // Persist compact geometry before expanding so we can return to the exact desktop spot.
        if guard.mode != "expanded" && normalized == "expanded" {
            if let (Ok(pos), Ok(size)) = (window.outer_position(), window.outer_size()) {
                if pos.x > -20000 && pos.y > -20000 {
                    guard.compact_x = Some(pos.x);
                    guard.compact_y = Some(pos.y);
                    guard.compact_w = Some(size.width);
                    guard.compact_h = Some(size.height);
                }
            }
        }
        guard.mode = normalized.to_string();
        let snapshot = guard.clone();
        drop(guard);
        save_window_state(app, &snapshot);
        snapshot
    };

    if normalized == "expanded" {
        let _ = window.set_skip_taskbar(false);
        let _ = window.set_always_on_top(false);
        let _ = window.set_size(Size::Logical(LogicalSize::new(EXPANDED_SIZE.0, EXPANDED_SIZE.1)));
        let _ = window.center();
    } else {
        let _ = window.set_skip_taskbar(true);
        let _ = window.set_always_on_top(normalized == "float");
        restore_compact_geometry(&window, &prev_state);
    }

    #[cfg(target_os = "windows")]
    if let Ok(hwnd) = window.hwnd() {
        desktop_win::apply_rounded_corners(hwnd.0 as isize);
        desktop_win::apply_placement_mode(hwnd.0 as isize, normalized);
    }

    if normalized != "desktop" {
        let _ = window.set_focus();
    }

    let _ = app.emit("focus:mode-change", normalized);
    Ok(())
}

#[tauri::command]
fn set_widget_mode(app: tauri::AppHandle, mode: String) -> Result<(), String> {
    apply_mode_internal(&app, &mode)
}

#[tauri::command]
fn get_widget_mode(state: State<'_, AppWindowState>) -> String {
    state
        .data
        .lock()
        .map(|g| g.mode.clone())
        .unwrap_or_else(|_| "desktop".to_string())
}

#[tauri::command]
fn hide_widget(app: tauri::AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        hide_main_window(&window);
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .invoke_handler(tauri::generate_handler![
            set_widget_mode,
            get_widget_mode,
            hide_widget
        ])
        .setup(|app| {
            let initial = load_window_state(app.handle());
            let initial_mode = initial.mode.clone();
            app.manage(AppWindowState {
                data: Mutex::new(initial),
                last_saved: Mutex::new(Instant::now()),
            });

            let show_item =
                MenuItem::with_id(app, "show", "Show / Hide Widget", true, None::<&str>)?;
            let desktop_item = MenuItem::with_id(
                app,
                "desktop",
                "Pin to Desktop Layer",
                true,
                None::<&str>,
            )?;
            let float_item = MenuItem::with_id(
                app,
                "float",
                "Float Always on Top",
                true,
                None::<&str>,
            )?;
            let expanded_item = MenuItem::with_id(
                app,
                "expanded",
                "Expanded Dashboard View",
                true,
                None::<&str>,
            )?;
            let refresh_item =
                MenuItem::with_id(app, "refresh", "Refresh Tasks", true, None::<&str>)?;
            let sep = PredefinedMenuItem::separator(app)?;
            let quit_item = MenuItem::with_id(app, "quit", "Quit Focus", true, None::<&str>)?;

            let menu = Menu::with_items(
                app,
                &[
                    &show_item,
                    &desktop_item,
                    &float_item,
                    &expanded_item,
                    &refresh_item,
                    &sep,
                    &quit_item,
                ],
            )?;

            let _tray = TrayIconBuilder::new()
                .icon(app.default_window_icon().unwrap().clone())
                .tooltip("Focus — Desktop Productivity Widget")
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "show" => {
                        if let Some(window) = app.get_webview_window("main") {
                            if window.is_visible().unwrap_or(false) {
                                hide_main_window(&window);
                            } else {
                                show_main_window(app, false);
                            }
                        }
                    }
                    "desktop" => {
                        let _ = apply_mode_internal(app, "desktop");
                    }
                    "float" => {
                        let _ = apply_mode_internal(app, "float");
                    }
                    "expanded" => {
                        let _ = apply_mode_internal(app, "expanded");
                    }
                    "refresh" => {
                        let _ = app.emit("focus:refresh", ());
                    }
                    "quit" => {
                        if let Some(state) = app.try_state::<AppWindowState>() {
                            if let Ok(guard) = state.data.lock() {
                                save_window_state(app, &guard);
                            }
                        }
                        app.exit(0);
                    }
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        let app = tray.app_handle();
                        if let Some(window) = app.get_webview_window("main") {
                            if window.is_visible().unwrap_or(false) {
                                hide_main_window(&window);
                            } else {
                                show_main_window(app, false);
                            }
                        }
                    }
                })
                .build(app)?;

            // Apply initial placement mode (defaults to true Desktop Layer mode).
            let _ = apply_mode_internal(app.handle(), &initial_mode);

            Ok(())
        })
        .on_window_event(|window, event| match event {
            WindowEvent::CloseRequested { api, .. } => {
                api.prevent_close();
                if let Some(main_win) = window.app_handle().get_webview_window("main") {
                    hide_main_window(&main_win);
                }
            }
            WindowEvent::Moved(pos) => {
                let app = window.app_handle();
                if let Some(state) = app.try_state::<AppWindowState>() {
                    let snapshot = state.data.lock().ok().and_then(|mut guard| {
                        if guard.mode != "expanded" && pos.x > -20000 && pos.y > -20000 {
                            guard.compact_x = Some(pos.x);
                            guard.compact_y = Some(pos.y);
                            Some(guard.clone())
                        } else {
                            None
                        }
                    });
                    if let Some(snap) = snapshot {
                        save_window_state_debounced(app, &state, &snap);
                    }
                }
            }
            WindowEvent::Resized(size) => {
                let app = window.app_handle();
                if let Some(state) = app.try_state::<AppWindowState>() {
                    let snapshot = state.data.lock().ok().and_then(|mut guard| {
                        if guard.mode != "expanded" && size.width >= 280 && size.height >= 320 {
                            guard.compact_w = Some(size.width);
                            guard.compact_h = Some(size.height);
                            Some(guard.clone())
                        } else {
                            None
                        }
                    });
                    if let Some(snap) = snapshot {
                        save_window_state_debounced(app, &state, &snap);
                    }
                }
            }
            _ => {}
        })
        .run(tauri::generate_context!())
        .expect("error while running Focus desktop application");
}
