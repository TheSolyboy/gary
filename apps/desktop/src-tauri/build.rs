/// Every command the app has. Naming them here makes each one closed until a capability opens it
/// for a window (capabilities/): the main window, which shows what Gary writes, must not be able to
/// answer a question about this PC or change its rules.
const COMMANDS: &[&str] = &[
    "local_gary",
    "update_kind",
    "save_download",
    "save_begin",
    "save_chunk",
    "save_end",
    "save_abort",
    "pc_node",
    "pc_mode",
    "pc_open",
    "pc_view",
    "pc_pair",
    "pc_unpair",
    "pc_on",
    "pc_rules",
    "pc_set_mode",
    "pc_answer",
    "pc_stop",
    "pc_pick_folder",
];

fn main() {
    let manifest = tauri_build::AppManifest::new().commands(COMMANDS);
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(manifest)).expect("tauri-build failed");
}
