// Konuşkan desktop shell.
// A local "setup" window checks Claude Code and uv, syncs the engine's Python env into the
// data dir, then spawns the engine, reads its first stdout line {"port","token","url"} and
// opens that URL in the "main" window. Only the setup window may call the commands below.
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};
use tauri::ipc::Channel;
use tauri::{AppHandle, Manager, RunEvent, WebviewUrl, WebviewWindowBuilder};

#[derive(Default)]
struct Procs {
    engine: Mutex<Option<Child>>,
    job: Mutex<Option<Child>>, // running uv install / uv sync, killed on exit
}

// ---------- paths ----------
fn home() -> PathBuf {
    PathBuf::from(std::env::var_os("HOME").unwrap_or_default())
}

// shortcut: macOS layout only (matches engine store.py), add Windows when the Windows build starts
fn data_dir() -> PathBuf {
    std::env::var_os("KONUSKAN_HOME")
        .map(PathBuf::from)
        .unwrap_or_else(|| home().join("Library/Application Support/Konuskan"))
}

fn venv_dir() -> PathBuf {
    data_dir().join("engine-venv")
}

fn engine_src(app: &AppHandle) -> Result<PathBuf, String> {
    if let Some(d) = std::env::var_os("KONUSKAN_ENGINE_DIR") {
        return Ok(PathBuf::from(d));
    }
    app.path().resource_dir().map(|d| d.join("engine")).map_err(|e| e.to_string())
}

/// PATH for child processes. Apps started from Finder get only /usr/bin:/bin:/usr/sbin:/sbin,
/// so add the usual install folders of claude and uv in front.
fn search_path() -> String {
    let h = home();
    let mut dirs: Vec<String> = [".local/bin", ".cargo/bin", ".claude/local"]
        .iter()
        .map(|d| h.join(d).to_string_lossy().into_owned())
        .collect();
    dirs.extend(["/opt/homebrew/bin".into(), "/usr/local/bin".into()]);
    if let Some(p) = std::env::var_os("PATH") {
        dirs.push(p.to_string_lossy().into_owned());
    }
    dirs.join(":")
}

fn which_in(name: &str, path: &str) -> Option<PathBuf> {
    use std::os::unix::fs::PermissionsExt;
    path.split(':').filter(|d| !d.is_empty()).map(|d| Path::new(d).join(name)).find(|p| {
        p.metadata().map(|m| m.is_file() && m.permissions().mode() & 0o111 != 0).unwrap_or(false)
    })
}

fn find_claude(path: &str) -> Option<PathBuf> {
    std::env::var_os("KONUSKAN_CLAUDE_CLI").map(PathBuf::from).or_else(|| which_in("claude", path))
}

// ---------- process helpers ----------
fn stop(mut child: Child, what: &str) {
    // SIGTERM lets the engine run its finally block (mic stop, Claude CLI close)
    unsafe { libc::kill(child.id() as i32, libc::SIGTERM) };
    let t = Instant::now();
    while t.elapsed() < Duration::from_secs(3) {
        if let Ok(Some(_)) = child.try_wait() {
            eprintln!("[shell] {what} exited after SIGTERM");
            return;
        }
        std::thread::sleep(Duration::from_millis(50));
    }
    let _ = child.kill();
    let _ = child.wait();
    eprintln!("[shell] {what} killed after 3 s");
}

/// Run a command, send each stdout/stderr line to the setup page, fail on non-zero exit.
fn run_streamed(app: &AppHandle, mut cmd: Command, on_line: &Channel<String>) -> Result<(), String> {
    let (reader, writer) = std::io::pipe().map_err(|e| e.to_string())?;
    cmd.stdin(Stdio::null())
        .stdout(writer.try_clone().map_err(|e| e.to_string())?)
        .stderr(writer);
    let child = cmd.spawn().map_err(|e| format!("{:?}: {e}", cmd.get_program()))?;
    drop(cmd); // closes our copies of the write end, so the read below ends with the child
    let procs = app.state::<Procs>();
    *procs.job.lock().unwrap() = Some(child);
    for line in BufReader::new(reader).lines().map_while(Result::ok) {
        let _ = on_line.send(line);
    }
    let Some(mut child) = procs.job.lock().unwrap().take() else {
        return Err("iptal edildi".into());
    };
    let status = child.wait().map_err(|e| e.to_string())?;
    if status.success() { Ok(()) } else { Err(format!("çıkış kodu {status}")) }
}

fn parse_first_line(line: &str) -> Result<String, String> {
    let v: serde_json::Value =
        serde_json::from_str(line).map_err(|e| format!("engine first line {line:?}: {e}"))?;
    let url = v["url"].as_str().ok_or("engine first line has no url")?.to_string();
    if !url.starts_with("http://127.0.0.1:") {
        return Err(format!("engine url is not local: {url}"));
    }
    Ok(url)
}

fn spawn_engine(path: &str, ui: &Path) -> Result<(Child, String), String> {
    let bin = venv_dir().join("bin/konuskan-engine");
    let mut cmd = Command::new(&bin);
    // stdin pipe stays open inside Child; if the shell dies the OS closes it and the engine exits
    cmd.arg("--watch-stdin")
        .current_dir(data_dir())
        .env("PATH", path)
        .env("KONUSKAN_UI", ui) // the installed engine package cannot find ../ui on its own
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit());
    if let Some(c) = find_claude(path) {
        cmd.env("KONUSKAN_CLAUDE_CLI", c);
    }
    let mut child = cmd.spawn().map_err(|e| format!("{}: {e}", bin.display()))?;
    let mut out = BufReader::new(child.stdout.take().ok_or("no engine stdout")?);
    let mut line = String::new();
    let url = out.read_line(&mut line).map_err(|e| e.to_string()).and_then(|_| parse_first_line(&line));
    match url {
        Ok(url) => {
            // keep draining so the engine never blocks on a full stdout pipe
            std::thread::spawn(move || {
                for l in out.lines().map_while(Result::ok) {
                    println!("[engine] {l}");
                }
            });
            Ok((child, url))
        }
        Err(e) => {
            stop(child, "engine");
            Err(e)
        }
    }
}

// ---------- commands (setup window only, see capabilities/setup.json) ----------
#[derive(serde::Serialize)]
struct Status {
    claude: Option<String>,
    logged_in: Option<bool>, // None = could not tell, do not block on it
    uv: Option<String>,
}

#[tauri::command]
async fn status() -> Status {
    eprintln!("[shell] setup: status");
    tauri::async_runtime::spawn_blocking(|| {
        let path = search_path();
        let claude = find_claude(&path);
        let logged_in = claude.as_ref().and_then(|c| {
            let out = Command::new(c).args(["auth", "status", "--json"]).env("PATH", &path).output().ok()?;
            let v: serde_json::Value = serde_json::from_slice(&out.stdout).ok()?;
            v["loggedIn"].as_bool()
        });
        Status {
            claude: claude.map(|p| p.display().to_string()),
            logged_in,
            uv: which_in("uv", &path).map(|p| p.display().to_string()),
        }
    })
    .await
    .expect("status task")
}

#[tauri::command]
async fn install_uv(app: AppHandle, on_line: Channel<String>) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        let mut cmd = Command::new("/bin/sh");
        // official installer; puts uv in ~/.local/bin without editing shell profiles
        cmd.args(["-c", "curl -LsSf https://astral.sh/uv/install.sh | sh"])
            .env("UV_NO_MODIFY_PATH", "1")
            .env("PATH", search_path());
        run_streamed(&app, cmd, &on_line)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn sync_engine(app: AppHandle, on_line: Channel<String>) -> Result<(), String> {
    eprintln!("[shell] setup: sync_engine");
    tauri::async_runtime::spawn_blocking(move || {
        let path = search_path();
        let uv = which_in("uv", &path).ok_or("uv bulunamadı")?;
        let src = engine_src(&app)?;
        std::fs::create_dir_all(data_dir()).map_err(|e| e.to_string())?;
        let mut cmd = Command::new(uv);
        // venv lives in the data dir: the bundle's Resources folder is read-only
        cmd.args(["sync", "--frozen", "--no-editable", "--no-dev", "--project"])
            .arg(&src)
            .env("UV_PROJECT_ENVIRONMENT", venv_dir())
            .env("PATH", &path);
        run_streamed(&app, cmd, &on_line)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn start_engine(app: AppHandle) -> Result<(), String> {
    eprintln!("[shell] setup: start_engine");
    // ui/ sits next to engine/ both in the bundle's Resources and in the repo
    let ui = engine_src(&app)?.parent().ok_or("engine dir has no parent")?.join("ui");
    let (child, url) = tauri::async_runtime::spawn_blocking(move || spawn_engine(&search_path(), &ui))
        .await
        .map_err(|e| e.to_string())??;
    *app.state::<Procs>().engine.lock().unwrap() = Some(child);
    let url = url.parse::<tauri::Url>().map_err(|e| e.to_string())?;
    WebviewWindowBuilder::new(&app, "main", WebviewUrl::External(url))
        .title("Konuşkan")
        .inner_size(440.0, 680.0)
        .build()
        .map_err(|e| e.to_string())?;
    if let Some(w) = app.get_webview_window("setup") {
        let _ = w.close();
    }
    Ok(())
}

fn main() {
    let app = tauri::Builder::default()
        .manage(Procs::default())
        .invoke_handler(tauri::generate_handler![status, install_uv, sync_engine, start_engine])
        .setup(|app| {
            WebviewWindowBuilder::new(app, "setup", WebviewUrl::App("index.html".into()))
                .title("Konuşkan kurulum")
                .inner_size(480.0, 420.0)
                .build()?;
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("failed to start Konuşkan shell");
    app.run(|app, ev| {
        if let RunEvent::Exit = ev {
            let procs = app.state::<Procs>();
            let job = procs.job.lock().unwrap().take();
            if let Some(mut job) = job {
                let _ = job.kill();
                let _ = job.wait();
            }
            let engine = procs.engine.lock().unwrap().take();
            if let Some(child) = engine {
                stop(child, "engine");
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn first_line_parses_local_url_only() {
        let ok = r#"{"port": 5, "token": "t", "url": "http://127.0.0.1:5/?token=t"}"#;
        assert_eq!(parse_first_line(ok).unwrap(), "http://127.0.0.1:5/?token=t");
        assert!(parse_first_line(r#"{"url": "http://evil.example/"}"#).is_err());
        assert!(parse_first_line("Traceback (most recent call last):").is_err());
        assert!(parse_first_line("").is_err());
    }

    #[test]
    fn which_in_finds_only_executables() {
        use std::os::unix::fs::PermissionsExt;
        let d = std::env::temp_dir().join(format!("konuskan-which-{}", std::process::id()));
        std::fs::create_dir_all(&d).unwrap();
        let (exe, plain) = (d.join("tool"), d.join("plain"));
        std::fs::write(&exe, "").unwrap();
        std::fs::write(&plain, "").unwrap();
        std::fs::set_permissions(&exe, std::fs::Permissions::from_mode(0o755)).unwrap();
        let path = format!("/nonexistent::{}", d.display());
        assert_eq!(which_in("tool", &path), Some(exe));
        assert_eq!(which_in("plain", &path), None);
        assert_eq!(which_in("missing", &path), None);
        std::fs::remove_dir_all(&d).unwrap();
    }
}
