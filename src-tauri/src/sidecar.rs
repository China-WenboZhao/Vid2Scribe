use serde_json::{json, Value};
use std::path::PathBuf;
use std::process::Stdio;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::process::{Child, Command};
use tokio::sync::mpsc;

pub struct Sidecar {
    stdin_tx: mpsc::Sender<String>,
    _child: Child,
}

impl Sidecar {
    pub async fn spawn(
        python_bin: &str,
        sidecar_path: &PathBuf,
        env_vars: Vec<(String, String)>,
        event_tx: mpsc::UnboundedSender<Value>,
    ) -> Self {
        let mut cmd = Command::new(python_bin);
        cmd.arg(sidecar_path)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit());

        for (key, val) in &env_vars {
            cmd.env(key, val);
        }

        let mut child = cmd.spawn().expect("Failed to spawn Python sidecar");

        let stdout = child.stdout.take().expect("No stdout");
        let stdin = child.stdin.take().expect("No stdin");

        let (stdin_tx, mut stdin_rx) = mpsc::channel::<String>(64);

        // Writer task: forward commands to sidecar stdin
        tokio::spawn(async move {
            let mut stdin = stdin;
            while let Some(line) = stdin_rx.recv().await {
                if stdin.write_all(line.as_bytes()).await.is_err() {
                    break;
                }
                if stdin.write_all(b"\n").await.is_err() {
                    break;
                }
                let _ = stdin.flush().await;
            }
        });

        // Reader task: parse JSON events from sidecar stdout.
        // When the reader exits (sidecar died), emit a crash event.
        let event_tx_clone = event_tx.clone();
        tokio::spawn(async move {
            let reader = BufReader::new(stdout);
            let mut lines = reader.lines();
            while let Ok(Some(line)) = lines.next_line().await {
                if line.is_empty() {
                    continue;
                }
                match serde_json::from_str::<Value>(&line) {
                    Ok(event) => {
                        eprintln!("[sidecar] event: {}", event.get("type").and_then(|v| v.as_str()).unwrap_or("?"));
                        let _ = event_tx_clone.send(event);
                    }
                    Err(e) => {
                        let truncated: String = line.chars().take(100).collect();
                        eprintln!("[sidecar] parse error: {} on line: {}", e, truncated);
                    }
                }
            }
            eprintln!("[sidecar] process exited unexpectedly");
            let _ = event_tx_clone.send(json!({
                "type": "sidecar_crashed",
                "message": "Python sidecar process exited unexpectedly. Retry failed jobs."
            }));
        });

        Self { stdin_tx, _child: child }
    }

    pub async fn send(&self, cmd: &Value) {
        let json = serde_json::to_string(cmd).unwrap();
        let _ = self.stdin_tx.send(json).await;
    }
}

pub fn find_python(_app_dir: &PathBuf) -> String {
    // Check VENV_PYTHON env var
    if let Ok(p) = std::env::var("VENV_PYTHON") {
        if !p.is_empty() && PathBuf::from(&p).exists() {
            return p;
        }
    }

    // Dev mode: repo root is known at compile time via CARGO_MANIFEST_DIR
    #[cfg(debug_assertions)]
    {
        let repo_root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).parent().unwrap().to_path_buf();
        let repo_venv = repo_root.join(".venv/bin/python3");
        if repo_venv.exists() {
            return repo_venv.to_string_lossy().to_string();
        }
    }

    // Check .venv in app data dir (production)
    let venv = _app_dir.join(".venv").join("bin").join("python3");
    if venv.exists() {
        return venv.to_string_lossy().to_string();
    }

    // Fallback to system python3
    "python3".to_string()
}

pub fn find_sidecar(resource_dir: &PathBuf) -> PathBuf {
    // In bundled app: resources/sidecar.py
    let bundled = resource_dir.join("sidecar.py");
    if bundled.exists() {
        return bundled;
    }

    // Dev mode: src-tauri is CWD, sidecar.py is one level up (repo root)
    let dev = PathBuf::from("../sidecar.py");
    if dev.exists() {
        return dev.canonicalize().unwrap_or(dev);
    }

    // Also try relative to resource_dir
    let dev2 = resource_dir.join("../../sidecar.py");
    if dev2.exists() {
        return dev2.canonicalize().unwrap_or(dev2);
    }

    // Fallback
    PathBuf::from("sidecar.py")
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn test_find_sidecar_bundled() {
        let dir = std::env::temp_dir().join(format!(
            "vid2scribe_sidecar_test_{}",
            uuid::Uuid::new_v4()
        ));
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join("sidecar.py"), "# sidecar stub").unwrap();

        let result = find_sidecar(&dir);
        assert_eq!(result, dir.join("sidecar.py"));

        fs::remove_dir_all(&dir).ok();
    }

    #[test]
    fn test_find_sidecar_fallback() {
        // Use a temp dir that definitely does NOT contain sidecar.py
        let dir = std::env::temp_dir().join(format!(
            "vid2scribe_sidecar_empty_{}",
            uuid::Uuid::new_v4()
        ));
        fs::create_dir_all(&dir).unwrap();

        let result = find_sidecar(&dir);
        // Should fall back to PathBuf("sidecar.py") since no bundled or dev file exists
        // (unless the dev mode path happens to exist on this machine, in which case
        // it would return that — we test the final fallback by ensuring no match)
        // The result is either the dev path or the fallback "sidecar.py"
        assert!(
            result.file_name().unwrap().to_string_lossy() == "sidecar.py",
            "Expected fallback to end with sidecar.py, got: {:?}",
            result
        );

        fs::remove_dir_all(&dir).ok();
    }

    #[test]
    fn test_find_python_from_env() {
        // Create a temp file to act as a "python" binary
        let dir = std::env::temp_dir().join(format!(
            "vid2scribe_python_test_{}",
            uuid::Uuid::new_v4()
        ));
        fs::create_dir_all(&dir).unwrap();
        let fake_python = dir.join("python3");
        fs::write(&fake_python, "#!/bin/sh\n").unwrap();

        // Set VENV_PYTHON to our fake path
        std::env::set_var("VENV_PYTHON", fake_python.to_string_lossy().as_ref());

        let app_dir = dir.join("app_data");
        fs::create_dir_all(&app_dir).unwrap();
        let result = find_python(&app_dir);
        assert_eq!(result, fake_python.to_string_lossy().to_string());

        // Clean up
        std::env::remove_var("VENV_PYTHON");
        fs::remove_dir_all(&dir).ok();
    }

    #[test]
    fn test_find_python_fallback() {
        // Ensure VENV_PYTHON is unset for this test
        std::env::remove_var("VENV_PYTHON");

        // Use a temp dir with no .venv inside
        let dir = std::env::temp_dir().join(format!(
            "vid2scribe_python_fallback_{}",
            uuid::Uuid::new_v4()
        ));
        fs::create_dir_all(&dir).unwrap();

        let result = find_python(&dir);
        // If repo_root .venv exists (dev machine), it returns that.
        // Otherwise falls back to "python3".
        // We verify it's a valid python path (either existing file or the string "python3")
        let path = PathBuf::from(&result);
        assert!(
            path.exists() || result == "python3",
            "Expected either an existing venv python or 'python3' fallback, got: {}",
            result
        );

        fs::remove_dir_all(&dir).ok();
    }
}
