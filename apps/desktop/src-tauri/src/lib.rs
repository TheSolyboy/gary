//! The desktop shell around the web UI. All of Gary lives in `gary serve`; the only thing the
//! shell does itself is read a local Gary's token file when the user asks it to. Requests to
//! `gary serve` go through the HTTP plugin, so a daemon on plain `http://` on another machine
//! is reachable from every webview (WKWebView on macOS may block it as mixed content).
//!
//! Updates come from the updater plugin (signed, from the latest GitHub release);
//! the web UI decides when to check and asks before it installs. `update_kind` tells it whether
//! this copy can replace itself.
//!
//! PC control (`pc`, off until this PC is paired) is the other thing the shell does itself.

mod pc;

use serde::Serialize;
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::Mutex;
use tauri::{Manager, State};

#[derive(Serialize)]
struct LocalGary {
    /// Where the local daemon says it listens (serve.json), when it runs.
    url: Option<String>,
    token: String,
}

fn gary_home(app: &tauri::AppHandle) -> Option<PathBuf> {
    if let Ok(home) = std::env::var("GARY_HOME") {
        if !home.trim().is_empty() {
            return Some(PathBuf::from(home));
        }
    }
    app.path().home_dir().ok().map(|home| home.join(".gary"))
}

fn local_url(home: &PathBuf) -> Option<String> {
    let text = std::fs::read_to_string(home.join("serve.json")).ok()?;
    let info: serde_json::Value = serde_json::from_str(&text).ok()?;
    let port = info.get("port")?.as_u64()?;
    let host = info.get("host").and_then(|h| h.as_str()).unwrap_or("127.0.0.1");
    let host = match host {
        "" | "0.0.0.0" | "::" => "127.0.0.1",
        other => other,
    };
    Some(format!("http://{host}:{port}"))
}

/// The token (and address) of a Gary on this machine, from `$GARY_HOME` or `~/.gary`.
#[tauri::command]
fn local_gary(app: tauri::AppHandle) -> Option<LocalGary> {
    let home = gary_home(&app)?;
    let token = std::fs::read_to_string(home.join("serve.token")).ok()?;
    let token = token.trim().to_string();
    if token.is_empty() {
        return None;
    }
    Some(LocalGary {
        url: local_url(&home),
        token,
    })
}

/// How this copy was installed, which decides whether it can update itself: `appimage` (Linux,
/// the AppImage replaces itself), `linux-package` (a .deb or another package the system
/// manages, which can't), `windows`, `windows-msi` or `macos`.
///
/// `windows-msi` is a copy installed from the old `.msi` (releases up to 0.1.36 on GitHub).
/// Releases are NSIS-only now, and the NSIS installer run as an update first uninstalls the MSI
/// copy with `msiexec /x`, which needs elevation; in passive mode that fails silently, after the
/// app has already quit, so the app closed and stayed old. Such a copy is sent to the download
/// page to install the `.exe` once instead.
#[tauri::command]
fn update_kind() -> &'static str {
    if cfg!(target_os = "windows") {
        if matches!(
            tauri::utils::platform::bundle_type(),
            Some(tauri::utils::config::BundleType::Msi)
        ) {
            "windows-msi"
        } else {
            "windows"
        }
    } else if cfg!(target_os = "macos") {
        "macos"
    } else if std::env::var_os("APPIMAGE").is_some_and(|path| !path.is_empty()) {
        "appimage"
    } else {
        "linux-package"
    }
}

/// `%XX` escapes back to bytes: the web UI sends the file name URI-encoded in a header.
fn percent_decode(text: &str) -> String {
    let bytes = text.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' && i + 2 < bytes.len() {
            let hex = std::str::from_utf8(&bytes[i + 1..i + 3])
                .ok()
                .and_then(|h| u8::from_str_radix(h, 16).ok());
            if let Some(byte) = hex {
                out.push(byte);
                i += 3;
                continue;
            }
        }
        out.push(bytes[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

/// A file name that is safe to write: no folders, no characters Windows refuses.
fn safe_name(name: &str) -> String {
    let cleaned: String = name
        .chars()
        .map(|c| match c {
            '/' | '\\' | ':' | '*' | '?' | '"' | '<' | '>' | '|' => '_',
            c if c.is_control() => '_',
            c => c,
        })
        .collect();
    let cleaned = cleaned.trim().trim_matches('.').to_string();
    if cleaned.is_empty() {
        "download".to_string()
    } else {
        cleaned
    }
}

fn downloads(app: &tauri::AppHandle) -> Result<PathBuf, String> {
    let dir = app
        .path()
        .download_dir()
        .or_else(|_| app.path().home_dir())
        .map_err(|e| e.to_string())?;
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    Ok(dir)
}

/// The downloads being written, by number.
#[derive(Default)]
struct Saves {
    last: AtomicU32,
    open: Mutex<HashMap<u32, gary_save::Part>>,
}

/// A big file comes piece by piece, so it is never whole in memory: `save_begin` with its
/// URI-encoded name, `save_chunk` with the bytes and the number in `x-save-id`, then
/// `save_end` (the path) or `save_abort` (nothing is left).
#[tauri::command(async)]
fn save_begin(app: tauri::AppHandle, saves: State<'_, Saves>, name: String) -> Result<u32, String> {
    let dir = downloads(&app)?;
    let part = gary_save::Part::begin(&dir, &safe_name(&percent_decode(&name)))
        .map_err(|e| e.to_string())?;
    let id = saves.last.fetch_add(1, Ordering::Relaxed) + 1;
    saves.open.lock().map_err(|e| e.to_string())?.insert(id, part);
    Ok(id)
}

#[tauri::command(async)]
fn save_chunk(saves: State<'_, Saves>, request: tauri::ipc::Request<'_>) -> Result<(), String> {
    let tauri::ipc::InvokeBody::Raw(data) = request.body() else {
        return Err("expected the file's bytes".into());
    };
    let id: u32 = request
        .headers()
        .get("x-save-id")
        .and_then(|value| value.to_str().ok())
        .and_then(|value| value.parse().ok())
        .ok_or("no download number")?;
    let mut open = saves.open.lock().map_err(|e| e.to_string())?;
    let part = open.get_mut(&id).ok_or("no such download")?;
    part.write(data).map_err(|e| e.to_string())
}

#[tauri::command(async)]
fn save_end(saves: State<'_, Saves>, id: u32) -> Result<String, String> {
    let part = saves.open.lock().map_err(|e| e.to_string())?.remove(&id);
    let path = part
        .ok_or("no such download")?
        .finish()
        .map_err(|e| e.to_string())?;
    Ok(path.to_string_lossy().into_owned())
}

#[tauri::command(async)]
fn save_abort(saves: State<'_, Saves>, id: u32) {
    if let Ok(mut open) = saves.open.lock() {
        open.remove(&id);
    }
}

/// Save a file the web UI hands over (a picture Gary sent, an artifact) in the Downloads
/// folder, as `name (1).ext` and so on when the name is taken. The webviews don't all download
/// on their own (WKWebView and WebKitGTK ignore a download link), so the app writes it itself.
/// The body is the file's bytes; the `x-file-name` header its URI-encoded name. Returns the path.
#[tauri::command]
fn save_download(app: tauri::AppHandle, request: tauri::ipc::Request<'_>) -> Result<String, String> {
    let tauri::ipc::InvokeBody::Raw(data) = request.body() else {
        return Err("expected the file's bytes".into());
    };
    let name = request
        .headers()
        .get("x-file-name")
        .and_then(|value| value.to_str().ok())
        .map(percent_decode)
        .unwrap_or_else(|| "download".into());
    let dir = downloads(&app)?;
    let path = gary_save::free_path(&dir, &safe_name(&name));
    std::fs::write(&path, data).map_err(|e| e.to_string())?;
    Ok(path.to_string_lossy().into_owned())
}

/// Voice mode needs the microphone. WebKitGTK has media streams off by default and denies a
/// request nobody answers, so on Linux both are turned on here: media streams on, and a
/// request for the microphone allowed (a camera is never asked for, and is refused). WebView2
/// (Windows) asks with its own prompt; WKWebView (macOS) is granted by wry, after the system's
/// own prompt, which needs NSMicrophoneUsageDescription (Info.plist) and the audio-input
/// entitlement (Entitlements.plist).
#[cfg(target_os = "linux")]
fn allow_microphone(window: &tauri::WebviewWindow) {
    use gtk::glib::prelude::*;
    use webkit2gtk::{PermissionRequestExt, SettingsExt, UserMediaPermissionRequest, WebViewExt};
    let _ = window.with_webview(|webview| {
        let view = webview.inner();
        if let Some(settings) = WebViewExt::settings(&view) {
            settings.set_enable_media_stream(true);
        }
        view.connect_permission_request(|_, request| {
            let Some(media) = request.downcast_ref::<UserMediaPermissionRequest>() else {
                return false; // anything else: WebKit's own default
            };
            if media.property::<bool>("is-for-video-device") {
                request.deny();
            } else {
                request.allow();
            }
            true
        });
    });
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        // first of all: a second start shows the window of the first. With PC control on, the app
        // may be running with its window closed, and two copies would take the PC's connection
        // from each other.
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| pc::show_main(app)))
        .setup(|_app| {
            pc::setup(_app.handle());
            #[cfg(target_os = "linux")]
            if let Some(window) = _app.get_webview_window("main") {
                allow_microphone(&window);
            }
            Ok(())
        })
        .plugin(tauri_plugin_store::Builder::default().build())
        .plugin(tauri_plugin_http::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .plugin(tauri_plugin_process::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_dialog::init())
        .manage(Saves::default())
        .on_window_event(pc::window_event)
        .invoke_handler(tauri::generate_handler![
            local_gary,
            update_kind,
            save_download,
            save_begin,
            save_chunk,
            save_end,
            save_abort,
            pc::pc_node,
            pc::pc_mode,
            pc::pc_open,
            pc::pc_view,
            pc::pc_pair,
            pc::pc_unpair,
            pc::pc_on,
            pc::pc_rules,
            pc::pc_set_mode,
            pc::pc_answer,
            pc::pc_stop,
            pc::pc_pick_folder
        ])
        .build(tauri::generate_context!())
        .expect("error while running Gary")
        .run(pc::run_event);
}
