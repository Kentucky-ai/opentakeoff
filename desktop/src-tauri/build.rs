fn main() {
    // Only the windowed app needs Tauri's build step (context, icons, capabilities). The headless launcher and the
    // unit tests build with `--no-default-features` and need no webview libraries.
    #[cfg(feature = "shell")]
    tauri_build::build();
}
