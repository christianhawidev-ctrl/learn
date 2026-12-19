// ELIMUVEX desktop shell (Tauri 2).
//
// The UI is the same React/Vite build as the website (frontendDist ../dist);
// API calls go to the deployment configured at build time via VITE_API_PREFIX,
// so desktop users sign in with the SAME account, school and permissions as
// the browser — no separate desktop identity, no embedded secrets.
pub fn run() {
    tauri::Builder::default()
        .run(tauri::generate_context!())
        .expect("error while running ELIMUVEX");
}
