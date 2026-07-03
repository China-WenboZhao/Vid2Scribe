use serde_json::Value;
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

        // Reader task: parse JSON events from sidecar stdout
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
                        let _ = event_tx.send(event);
                    }
                    Err(e) => {
                        eprintln!("[sidecar] parse error: {} on line: {}", e, &line[..line.len().min(100)]);
                    }
                }
            }
            eprintln!("[sidecar] stdout reader exited");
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
    let repo_root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).parent().unwrap().to_path_buf();
    let repo_venv = repo_root.join(".venv/bin/python3");
    if repo_venv.exists() {
        return repo_venv.to_string_lossy().to_string();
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
