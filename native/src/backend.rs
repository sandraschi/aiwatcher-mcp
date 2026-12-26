use std::fs::{self, File, OpenOptions};
use std::io::Write;
use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::thread;
use std::time::Duration;

use tauri::path::BaseDirectory;
use tauri::{AppHandle, Emitter, Manager};

pub struct BackendProcess(pub Mutex<Option<Child>>);

const BACKEND_NAME: &str = "aiwatcher-mcp-backend.exe";
/// The installed app's own port. The dev server and the service use 10946.
const BACKEND_PORT: u16 = 11340;
const BACKEND_TAG: &str = "aiwatcher-mcp-backend-x86_64-pc-windows-msvc.exe";
const ENV_PORT: &str = "AIWATCHER_MCP_PORT";
const ENV_HOST: &str = "AIWATCHER_MCP_HOST";
const ENV_TAURI: &str = "AIWATCHER_MCP_TAURI";

fn dev_backend_path() -> Option<PathBuf> {
    if !cfg!(debug_assertions) { return None; }
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("binaries").join(BACKEND_TAG);
    path.exists().then_some(path)
}

fn log_line(app: &AppHandle, message: &str) {
    eprintln!("[backend] {message}");
    if let Ok(dir) = app.path().app_log_dir() {
        let _ = fs::create_dir_all(&dir);
        let log_path = dir.join("backend-spawn.log");
        if let Ok(mut file) = OpenOptions::new().create(true).append(true).open(log_path) {
            let _ = writeln!(file, "{message}");
        }
    }
}

fn resolve_bundled_backend(app: &AppHandle) -> Result<PathBuf, String> {
    let mut tried = Vec::new();
    // resources/ FIRST: an orphaned flat copy at the install root must never win.
    let rp = format!("resources/{BACKEND_NAME}");
    if let Ok(path) = app.path().resolve(&rp, BaseDirectory::Resource) {
        tried.push(path.display().to_string());
        if path.exists() { return Ok(path); }
    }
    if let Ok(dir) = app.path().executable_dir() {
        let path = dir.join("resources").join(BACKEND_NAME);
        tried.push(path.display().to_string());
        if path.exists() { return Ok(path); }
    }
    if let Ok(path) = app.path().resolve(BACKEND_NAME, BaseDirectory::Resource) {
        tried.push(path.display().to_string());
        if path.exists() { return Ok(path); }
    }
    Err(format!("bundled backend missing (tried: {})", tried.join("; ")))
}

fn install_dir_from_backend(path: &PathBuf) -> PathBuf {
    if let Some(parent) = path.parent() {
        if parent.file_name().is_some_and(|n| n.eq_ignore_ascii_case("resources")) {
            if let Some(install_dir) = parent.parent() { return install_dir.to_path_buf(); }
        }
        return parent.to_path_buf();
    }
    PathBuf::from(".")
}

pub fn materialize_backend(app: &AppHandle) -> Result<PathBuf, String> {
    if let Some(dev_path) = dev_backend_path() {
        log_line(app, &format!("using dev backend: {}", dev_path.display()));
        return Ok(dev_path);
    }
    let bundled = resolve_bundled_backend(app)?;
    log_line(app, &format!("using bundled backend: {}", bundled.display()));
    // Strip Windows extended-length prefix
    let s = bundled.to_string_lossy().to_string();
    let clean = s.strip_prefix("\\\\?\\").map(PathBuf::from).unwrap_or(bundled.clone());
    Ok(clean)
}

/// Stops the backend with its whole process tree: the PyInstaller onefile exe is only a
/// launcher, and killing it alone leaves the real server running (BUG-136).
pub fn stop_managed_child(state: &BackendProcess) {
    if let Some(mut child) = state.0.lock().unwrap().take() {
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            // Before kill(): once the launcher is gone, /T cannot find the server through it.
            let _ = Command::new("taskkill")
                .args(["/F", "/T", "/PID", &child.id().to_string()])
                .creation_flags(0x0800_0000) // CREATE_NO_WINDOW
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status();
        }
        let _ = child.kill();
        let _ = child.wait();
    }
}

/// Stops a backend that an earlier run of this app left behind: after a crash, or from a
/// version that stopped only the launcher (BUG-136). Without this the app would use that old
/// server, also after an update.
///
/// Only processes started from this app's own backend file whose parent has ended count as
/// left behind. A dev server, a service or a second open window is not touched.
fn stop_leftover_backend(backend_path: &std::path::Path) {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const SCRIPT: &str = "$all = Get-CimInstance Win32_Process; \
            $left = foreach ($p in $all) { \
                if ($p.ExecutablePath -ne $env:LEFTOVER_EXE) { continue }; \
                $parent = $all | Where-Object ProcessId -eq $p.ParentProcessId; \
                if (-not $parent -or $parent.CreationDate -gt $p.CreationDate) { $p.ProcessId } \
            }; \
            foreach ($id in $left) { taskkill.exe /F /T /PID $id }; \
            if ($left) { Start-Sleep -Milliseconds 500 }";
        let exe = backend_path.to_string_lossy();
        let _ = Command::new("powershell.exe")
            .args(["-NoProfile", "-Command", SCRIPT])
            .env("LEFTOVER_EXE", exe.strip_prefix(r"\\?\").unwrap_or(&exe))
            .creation_flags(0x0800_0000) // CREATE_NO_WINDOW
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
    }
}

pub fn spawn_backend(app: AppHandle, state: &BackendProcess) -> Result<String, String> {
    stop_managed_child(state);
    let backend_path = materialize_backend(&app)?;
    stop_leftover_backend(&backend_path);

    let addr = SocketAddr::from(([127, 0, 0, 1], BACKEND_PORT));
    // The check below only sees that something answers on the port, so another server
    // there would pass for this app's backend.
    if TcpStream::connect_timeout(&addr, Duration::from_millis(500)).is_ok() {
        let msg = format!("Port {BACKEND_PORT} is in use by another program");
        log_line(&app, &msg);
        return Err(msg);
    }

    let workdir = app.path().executable_dir().ok().unwrap_or_else(|| {
        install_dir_from_backend(&backend_path)
    });

    log_line(&app, &format!("spawning {} (cwd {}) on port {BACKEND_PORT}", backend_path.display(), workdir.display()));

    // Set CORS origins — backend app already includes tauri://localhost; set TAURI flag
    let mut command = Command::new(&backend_path);
    command
        .current_dir(&workdir)
        .env(ENV_PORT, BACKEND_PORT.to_string())
        .env(ENV_HOST, "127.0.0.1")
        .env(ENV_TAURI, "1")
        .env_remove("MCP_TRANSPORT")
        .stdout(Stdio::null()); // stdout to NUL — pipe buffer hangs the backend

    // Redirect stderr to log file for crash tracebacks
    let stderr_path = app.path().app_log_dir().ok().map(|d| {
        let _ = fs::create_dir_all(&d);
        d.join("backend-stderr.log")
    });
    if let Some(ref p) = stderr_path {
        if let Ok(f) = File::create(p) { command.stderr(f); }
        else { command.stderr(Stdio::null()); }
    } else {
        command.stderr(Stdio::null());
    }

    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NO_WINDOW);
    }

    let child = command.spawn()
        .map_err(|e| format!("Failed to spawn {}: {e}", backend_path.display()))?;

    state.0.lock().unwrap().replace(child);

    // TCP health poll (up to 90 attempts × 2s = 3 min)
    let app_health = app.clone();
    thread::spawn(move || {
        for attempt in 0..90 {
            thread::sleep(Duration::from_secs(2));
            match TcpStream::connect_timeout(&addr, Duration::from_secs(2)) {
                Ok(_) => {
                    log_line(&app_health, &format!("Backend health check PASSED on port {BACKEND_PORT} (attempt {})", attempt + 1));
                    let _ = app_health.emit("backend-status", "ready");
                    return;
                }
                Err(e) => {
                    log_line(&app_health, &format!("Backend health check: {e} (attempt {})", attempt + 1));
                }
            }
        }
        log_line(&app_health, &format!("Backend health check FAILED - not listening on port {BACKEND_PORT} after 90 attempts"));
        let _ = app_health.emit("backend-status", "error: backend not reachable");
    });

    Ok(format!("Backend starting on port {BACKEND_PORT}"))
}
