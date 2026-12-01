//! The desktop shell around the web UI. All of Gary lives in `gary serve`; the only thing the
//! shell does itself is read a local Gary's token file when the user asks it to. Requests to
//! `gary serve` go through the HTTP plugin, so a daemon on plain `http://` on another machine
//! is reachable from every webview (WKWebView on macOS may block it as mixed content).
//!
//! Updates come from the updater plugin (signed, from the latest GitHub release);
//! the web UI decides when to check and asks before it installs. `update_kind` tells it whether
//! this copy can replace itself.

use serde::Serialize;
use std::path::PathBuf;
use tauri::Manager;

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

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_store::Builder::default().build())
        .plugin(tauri_plugin_http::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .plugin(tauri_plugin_process::init())
        .plugin(tauri_plugin_opener::init())
        .invoke_handler(tauri::generate_handler![local_gary, update_kind])
        .run(tauri::generate_context!())
        .expect("error while running Gary");
}
