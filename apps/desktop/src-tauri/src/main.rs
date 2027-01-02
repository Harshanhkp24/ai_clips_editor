#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::net::TcpStream;
use std::path::PathBuf;
use std::process::{Child, Command};
use std::sync::Mutex;
use std::time::Duration;

use keyring::Entry;
use tauri::{Manager, RunEvent};

const KEYRING_SERVICE: &str = "com.clipsai.desktop";
const API_ADDR: &str = "127.0.0.1:8134";

struct ApiProcess(Mutex<Option<Child>>);

fn api_is_listening() -> bool {
    TcpStream::connect_timeout(&API_ADDR.parse().unwrap(), Duration::from_millis(250)).is_ok()
}

fn find_repo_root() -> PathBuf {
    let mut dir = std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."));
    for _ in 0..5 {
        if dir.join("services").join("api").join("app").join("main.py").is_file() {
            return dir;
        }
        if !dir.pop() {
            break;
        }
    }
    std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."))
}

fn spawn_local_api() -> Option<Child> {
    if api_is_listening() {
        return None;
    }
    let root = find_repo_root();
    let venv_python = if cfg!(windows) {
        root.join(".venv").join("Scripts").join("python.exe")
    } else {
        root.join(".venv").join("bin").join("python")
    };
    let python = if venv_python.is_file() {
        venv_python
    } else {
        PathBuf::from(if cfg!(windows) { "python" } else { "python3" })
    };

    Command::new(python)
        .current_dir(&root)
        .env("PYTHONPATH", &root)
        .args([
            "-m",
            "uvicorn",
            "services.api.app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8134",
        ])
        .spawn()
        .ok()
}

#[tauri::command]
fn set_api_key(provider: String, api_key: String) -> Result<(), String> {
    let entry = Entry::new(KEYRING_SERVICE, &provider).map_err(|e| e.to_string())?;
    entry.set_password(api_key.trim()).map_err(|e| e.to_string())
}

#[tauri::command]
fn has_api_key(provider: String) -> bool {
    Entry::new(KEYRING_SERVICE, &provider)
        .and_then(|e| e.get_password())
        .map(|v| !v.trim().is_empty())
        .unwrap_or(false)
}

#[tauri::command]
fn delete_api_key(provider: String) -> Result<(), String> {
    let entry = Entry::new(KEYRING_SERVICE, &provider).map_err(|e| e.to_string())?;
    let _ = entry.delete_credential();
    Ok(())
}

#[tauri::command]
fn local_api_status() -> bool {
    api_is_listening()
}

fn main() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(ApiProcess(Mutex::new(None)))
        .setup(|app| {
            if let Some(child) = spawn_local_api() {
                if let Some(state) = app.try_state::<ApiProcess>() {
                    if let Ok(mut guard) = state.0.lock() {
                        *guard = Some(child);
                    }
                }
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            set_api_key,
            has_api_key,
            delete_api_key,
            local_api_status
        ])
        .build(tauri::generate_context!())
        .expect("error while building Clips AI desktop shell");

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            if let Some(state) = app_handle.try_state::<ApiProcess>() {
                if let Ok(mut guard) = state.0.lock() {
                    if let Some(mut child) = guard.take() {
                        let _ = child.kill();
                    }
                }
            }
        }
    });
}
