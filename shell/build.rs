fn main() {
    // listing the commands makes them permission-gated: only windows in capabilities/setup.json may call them
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(
        tauri_build::AppManifest::new().commands(&["status", "install_uv", "sync_engine", "start_engine"]),
    ))
    .expect("tauri build");
}
