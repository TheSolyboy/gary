//! PC control in the app (docs/design/pc.md): the window where the person at this PC sees what
//! Gary asks for and sets the rules, and the tray icon that says it is on. Everything that decides
//! is in the `gary-pc` crate.
//!
//! The window is one of its own, labelled `pc`, and nothing but that window can answer a question
//! or change a rule: the main window shows what Gary writes, themes and artifacts included, so it
//! gets to open the `pc` window, to read which mode is on, and no further. The capabilities say so, and every command here
//! checks the label again.

use gary_pc::client::{Pc, Tell, View};
use gary_pc::rules::{Mode, Rules};
use serde::Serialize;
use std::sync::Arc;
use tauri::image::Image;
use tauri::menu::{CheckMenuItem, Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::{AppHandle, Emitter, Manager, RunEvent, State, UserAttentionType, WebviewWindow, Window, WindowEvent};
use tauri_plugin_dialog::DialogExt;
use tauri_plugin_store::StoreExt;

const WINDOW: &str = "pc";
/// One icon for each mode, by its id, so that a change of mode makes a new one.
const TRAYS: [(Mode, &str); 3] = [(Mode::Ask, "pc"), (Mode::Auto, "pc-auto"), (Mode::Skip, "pc-skip")];

/// None when the app's own folder cannot be used: then there is no PC control.
pub struct Control(Option<Arc<Pc>>);

impl Control {
    fn pc(&self) -> Result<&Arc<Pc>, String> {
        self.0.as_ref().ok_or_else(|| "The app cannot write to its own folder.".to_string())
    }
}

pub fn setup(app: &AppHandle) {
    let handle = app.clone();
    let made = (|| {
        let paths = app.path();
        let config = paths.app_config_dir().map_err(|error| error.to_string())?;
        let own = [paths.app_data_dir(), paths.app_local_data_dir()].into_iter().flatten().chain([config.clone()]);
        let home = paths.home_dir().map_err(|error| error.to_string())?;
        let runtime = tauri::async_runtime::handle().inner().clone();
        Pc::new(config.join("pc"), own.collect(), home, runtime, move |tell| told(&handle, tell))
    })();
    if let Err(why) = &made {
        eprintln!("PC control is not available: {why}");
    }
    let pc = made.ok();
    app.manage(Control(pc.clone()));
    if let Some(pc) = pc {
        pc.start();
        show_state(app);
    }
}

/// Called from the client, on any thread.
fn told(app: &AppHandle, tell: Tell) {
    let _ = app.emit_to(WINDOW, "pc", ());
    let handle = app.clone();
    if tell == Tell::Asking {
        // a thread of its own: making a window on the event loop's thread hangs on Windows
        std::thread::spawn(move || ask(&handle));
    } else {
        let _ = app.run_on_main_thread(move || show_state(&handle));
    }
}

/// Bring the question up without taking the keyboard from whoever is typing.
fn ask(app: &AppHandle) {
    if let Ok(window) = open(app, false) {
        let _ = window.set_always_on_top(true);
        let _ = window.request_user_attention(Some(UserAttentionType::Critical));
    }
}

fn open(app: &AppHandle, focus: bool) -> Result<WebviewWindow, String> {
    if let Some(window) = app.get_webview_window(WINDOW) {
        let _ = window.unminimize();
        let _ = window.show();
        if focus {
            let _ = window.set_focus();
        }
        return Ok(window);
    }
    tauri::WebviewWindowBuilder::new(app, WINDOW, tauri::WebviewUrl::App("pc.html".into()))
        .title(title(control(app).map_or(Mode::Ask, |pc| pc.mode())))
        .inner_size(600.0, 760.0)
        .min_inner_size(460.0, 480.0)
        .focused(focus)
        .build()
        .map_err(|error| error.to_string())
}

pub fn show_main(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

fn control(app: &AppHandle) -> Option<Arc<Pc>> {
    app.try_state::<Control>()?.0.clone()
}

/// The tray icon is there while PC control is on, and the window stops being on top when the last
/// question is answered. On the main thread only.
fn show_state(app: &AppHandle) {
    let Some(pc) = control(app) else { return };
    if pc.view().questions.is_empty() {
        if let Some(window) = app.get_webview_window(WINDOW) {
            let _ = window.set_always_on_top(false);
        }
    }
    if let Some(window) = app.get_webview_window(WINDOW) {
        let _ = window.set_title(title(pc.mode()));
    }
    let (on, mode) = (pc.on(), pc.mode());
    let mut gone = false;
    for (other, id) in TRAYS {
        if !(on && other == mode) && app.tray_by_id(id).is_some() {
            let _ = app.remove_tray_by_id(id);
            gone = true;
        }
    }
    if on && !has_tray(app) && tray_works() {
        if let Err(error) = make_tray(app, mode) {
            eprintln!("no tray icon: {error}");
        }
    }
    // nothing says the app runs any more, so a window that was closed comes back
    if gone
        && !has_tray(app)
        && app.get_webview_window("main").is_some_and(|window| !window.is_visible().unwrap_or(true))
    {
        show_main(app);
    }
}

fn has_tray(app: &AppHandle) -> bool {
    TRAYS.iter().any(|(_, id)| app.tray_by_id(*id).is_some())
}

fn title(mode: Mode) -> &'static str {
    match mode {
        Mode::Skip => "Gary on this PC: permissions are skipped",
        _ => "Gary on this PC",
    }
}

/// The app's icon with a red dot in its corner, while the permissions are skipped.
fn warning_icon(icon: &Image<'_>) -> Image<'static> {
    let (width, height) = (icon.width() as i64, icon.height() as i64);
    let mut pixels = icon.rgba().to_vec();
    let size = width.min(height) / 4;
    for y in 0..height {
        for x in 0..width {
            let (right, down) = (x - (width - 1 - size), y - (height - 1 - size));
            if right * right + down * down <= size * size {
                let at = ((y * width + x) * 4) as usize;
                pixels[at..at + 4].copy_from_slice(&[255, 59, 48, 255]);
            }
        }
    }
    Image::new_owned(pixels, icon.width(), icon.height())
}

fn make_tray(app: &AppHandle, mode: Mode) -> tauri::Result<()> {
    let (tooltip, line) = match mode {
        Mode::Ask => ("Gary can use this PC", "He asks first"),
        Mode::Auto => ("Gary can use this PC (Auto)", "Auto: he rarely asks"),
        Mode::Skip => ("Gary can do anything on this PC: permissions are skipped", "PERMISSIONS ARE SKIPPED"),
    };
    let id = TRAYS.iter().find(|(known, _)| *known == mode).map_or("pc", |(_, id)| *id);
    let menu = Menu::with_items(
        app,
        &[
            &MenuItem::with_id(app, "main", "Open Gary", true, None::<&str>)?,
            &MenuItem::with_id(app, "rules", "Gary on this PC", true, None::<&str>)?,
            &PredefinedMenuItem::separator(app)?,
            &MenuItem::with_id(app, "mode", line, false, None::<&str>)?,
            &MenuItem::with_id(app, "ask", "Go back to asking first", mode != Mode::Ask, None::<&str>)?,
            &CheckMenuItem::with_id(app, "on", "PC control is on", true, true, None::<&str>)?,
            &MenuItem::with_id(app, "stop", "Stop everything he does here", true, None::<&str>)?,
            &PredefinedMenuItem::separator(app)?,
            &MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?,
        ],
    )?;
    let mut tray = TrayIconBuilder::with_id(id)
        .tooltip(tooltip)
        .menu(&menu)
        .on_menu_event(|app, event| match event.id().as_ref() {
            "main" => show_main(app),
            "rules" => {
                let app = app.clone();
                std::thread::spawn(move || open(&app, true));
            }
            "on" => {
                if let Some(pc) = control(app) {
                    let _ = pc.turn(false);
                }
            }
            // down only: up is chosen in the window
            "ask" => {
                if let Some(pc) = control(app) {
                    let _ = pc.set_mode(Mode::Ask);
                }
            }
            "stop" => {
                if let Some(pc) = control(app) {
                    pc.stop_all();
                }
            }
            "quit" => app.exit(0),
            _ => {}
        });
    if let Some(icon) = app.default_window_icon() {
        tray = tray.icon(if mode == Mode::Skip { warning_icon(icon) } else { icon.clone() });
    }
    tray.build(app).map(|_| ())
}

/// The library a tray icon needs is not on every Linux, and the app would end without it.
fn tray_works() -> bool {
    #[cfg(target_os = "linux")]
    {
        const NAMES: [&std::ffi::CStr; 4] = [
            c"libayatana-appindicator3.so.1",
            c"libappindicator3.so.1",
            c"libayatana-appindicator3.so",
            c"libappindicator3.so",
        ];
        // SAFETY: opening a library by name; it stays loaded, as the tray needs it to.
        NAMES.iter().any(|name| unsafe { !libc::dlopen(name.as_ptr(), libc::RTLD_LAZY).is_null() })
    }
    #[cfg(not(target_os = "linux"))]
    true
}

/// Closing the main window leaves the app running while PC control is on and the tray icon shows
/// it. Otherwise closing it ends the app, as always.
pub fn window_event(window: &Window, event: &WindowEvent) {
    let WindowEvent::CloseRequested { api, .. } = event else { return };
    if window.label() != "main" {
        return;
    }
    let app = window.app_handle();
    if control(app).is_some_and(|pc| pc.on()) && has_tray(app) {
        api.prevent_close();
        let _ = window.hide();
    } else if let Some(other) = app.get_webview_window(WINDOW) {
        let _ = other.destroy();
    }
}

pub fn run_event(app: &AppHandle, event: RunEvent) {
    match event {
        RunEvent::Exit => {
            let Some(pc) = control(app) else { return };
            // a command he runs ends with the app; a moment for that to happen
            if pc.stop_all() {
                std::thread::sleep(std::time::Duration::from_millis(500));
            }
            pc.restore();
        }
        #[cfg(target_os = "macos")]
        RunEvent::Reopen { has_visible_windows: false, .. } => show_main(app),
        _ => {}
    }
}

// the main window's commands ------------------------------------------------------------------

/// The id Gary knows this PC by, sent along with what is written here so that "this PC" means it.
#[tauri::command]
pub fn pc_node(control: State<'_, Control>) -> Option<String> {
    control.0.as_ref().filter(|pc| pc.on()).and_then(|pc| pc.node())
}

/// The mode, to show it; None while PC control is off. Changing it is `pc_set_mode`, which this
/// window does not have.
#[tauri::command]
pub fn pc_mode(control: State<'_, Control>) -> Option<Mode> {
    control.0.as_ref().filter(|pc| pc.on()).map(|pc| pc.mode())
}

#[tauri::command]
pub async fn pc_open(app: AppHandle) -> Result<(), String> {
    open(&app, true).map(|_| ())
}

// the pc window's commands --------------------------------------------------------------------

fn only_pc(window: &WebviewWindow) -> Result<(), String> {
    if window.label() == WINDOW {
        Ok(())
    } else {
        Err("Only the window for this PC can do that.".into())
    }
}

/// Where the app is connected to, from the same store the web UI keeps it in.
fn connection(app: &AppHandle) -> Option<(String, String)> {
    let store = app.store("connection.json").ok()?;
    let text = |key: &str| store.get(key).and_then(|value| value.as_str().map(str::to_string));
    Some((text("url")?, text("token")?)).filter(|(url, token)| !url.is_empty() && !token.is_empty())
}

#[derive(Serialize)]
pub struct Shown {
    #[serde(flatten)]
    view: View,
    /// The Gary the app is connected to, which pairing would pair with.
    gary: Option<String>,
    system: &'static str,
    /// What this computer is called.
    computer: Option<&'static str>,
    /// Without a tray icon the app has to stay open.
    tray: bool,
}

#[tauri::command]
pub fn pc_view(app: AppHandle, window: WebviewWindow, control: State<'_, Control>) -> Result<Shown, String> {
    only_pc(&window)?;
    Ok(Shown {
        view: control.pc()?.view(),
        gary: connection(&app).map(|(url, _)| url),
        system: gary_pc::client::system(),
        computer: gary_pc::computer::name(),
        tray: tray_works(),
    })
}

#[tauri::command]
pub async fn pc_pair(app: AppHandle, window: WebviewWindow, name: String) -> Result<(), String> {
    only_pc(&window)?;
    let (url, token) = connection(&app).ok_or("Connect the app to Gary first.")?;
    let pc = control(&app).ok_or("The app cannot write to its own folder.")?;
    let name = name.trim();
    pc.pair(&url, &token, if name.is_empty() { gary_pc::computer::name().unwrap_or("PC") } else { name }).await
}

#[tauri::command]
pub async fn pc_unpair(app: AppHandle, window: WebviewWindow) -> Result<(), String> {
    only_pc(&window)?;
    control(&app).ok_or("The app cannot write to its own folder.")?.unpair().await;
    Ok(())
}

#[tauri::command]
pub fn pc_on(window: WebviewWindow, control: State<'_, Control>, on: bool) -> Result<(), String> {
    only_pc(&window)?;
    control.pc()?.turn(on)
}

#[tauri::command]
pub fn pc_rules(window: WebviewWindow, control: State<'_, Control>, rules: Rules) -> Result<(), String> {
    only_pc(&window)?;
    control.pc()?.set_rules(rules)
}

#[tauri::command]
pub fn pc_set_mode(window: WebviewWindow, control: State<'_, Control>, mode: Mode) -> Result<(), String> {
    only_pc(&window)?;
    control.pc()?.set_mode(mode)
}

#[tauri::command]
pub fn pc_answer(
    window: WebviewWindow,
    control: State<'_, Control>,
    id: String,
    yes: bool,
    always: bool,
) -> Result<(), String> {
    only_pc(&window)?;
    control.pc()?.answer(&id, yes, always)
}

#[tauri::command]
pub fn pc_stop(window: WebviewWindow, control: State<'_, Control>) -> Result<(), String> {
    only_pc(&window)?;
    control.pc()?.stop_all();
    Ok(())
}

#[tauri::command]
pub async fn pc_pick_folder(app: AppHandle, window: WebviewWindow) -> Result<Option<String>, String> {
    only_pc(&window)?;
    let (send, receive) = std::sync::mpsc::channel();
    app.dialog().file().set_parent(&window).pick_folder(move |folder| {
        let _ = send.send(folder);
    });
    let folder = tauri::async_runtime::spawn_blocking(move || receive.recv().ok().flatten())
        .await
        .map_err(|error| error.to_string())?;
    Ok(folder.and_then(|folder| folder.into_path().ok()).map(|path| path.display().to_string()))
}
