use rusqlite::{Connection, params};
use serde::{Deserialize, Serialize};
use std::path::Path;
use std::sync::Mutex;

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Job {
    pub id: String,
    pub url: String,
    pub title: String,
    pub state: String,
    pub current_stage: Option<String>,
    pub completed_stages: Vec<String>,
    pub keyframes: Vec<String>,
    pub created_at: i64,
    pub updated_at: i64,
    pub error_message: Option<String>,
    pub notes_path: Option<String>,
    pub stage_pct: i32,
}

pub struct Database {
    conn: Mutex<Connection>,
}

impl Database {
    pub fn open(path: &Path) -> Self {
        let conn = Connection::open(path).expect("Failed to open database");
        conn.execute_batch("PRAGMA journal_mode=WAL;").unwrap();
        conn.execute_batch(
            "CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                url TEXT NOT NULL,
                title TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT 'running',
                current_stage TEXT,
                completed_stages TEXT NOT NULL DEFAULT '[]',
                keyframes TEXT NOT NULL DEFAULT '[]',
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL,
                error_message TEXT,
                notes_path TEXT,
                stage_pct INTEGER NOT NULL DEFAULT 0
            );"
        ).unwrap();
        Self { conn: Mutex::new(conn) }
    }

    pub fn insert_job(&self, job: &Job) {
        let conn = self.conn.lock().unwrap();
        conn.execute(
            "INSERT INTO jobs (id, url, title, state, current_stage, completed_stages, keyframes, created_at, updated_at, error_message, notes_path, stage_pct)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12)",
            params![
                job.id, job.url, job.title, job.state, job.current_stage,
                serde_json::to_string(&job.completed_stages).unwrap(),
                serde_json::to_string(&job.keyframes).unwrap(),
                job.created_at, job.updated_at, job.error_message, job.notes_path, job.stage_pct
            ],
        ).unwrap();
    }

    pub fn get_all_jobs(&self) -> Vec<Job> {
        let conn = self.conn.lock().unwrap();
        let mut stmt = conn.prepare(
            "SELECT id, url, title, state, current_stage, completed_stages, keyframes, created_at, updated_at, error_message, notes_path, stage_pct FROM jobs ORDER BY created_at DESC"
        ).unwrap();
        stmt.query_map([], |row| {
            let completed: String = row.get(5)?;
            let keyframes: String = row.get(6)?;
            Ok(Job {
                id: row.get(0)?,
                url: row.get(1)?,
                title: row.get(2)?,
                state: row.get(3)?,
                current_stage: row.get(4)?,
                completed_stages: serde_json::from_str(&completed).unwrap_or_default(),
                keyframes: serde_json::from_str(&keyframes).unwrap_or_default(),
                created_at: row.get(7)?,
                updated_at: row.get(8)?,
                error_message: row.get(9)?,
                notes_path: row.get(10)?,
                stage_pct: row.get(11)?,
            })
        }).unwrap().filter_map(|r| r.ok()).collect()
    }

    pub fn get_job(&self, id: &str) -> Option<Job> {
        let conn = self.conn.lock().unwrap();
        let mut stmt = conn.prepare(
            "SELECT id, url, title, state, current_stage, completed_stages, keyframes, created_at, updated_at, error_message, notes_path, stage_pct FROM jobs WHERE id = ?1"
        ).unwrap();
        stmt.query_row(params![id], |row| {
            let completed: String = row.get(5)?;
            let keyframes: String = row.get(6)?;
            Ok(Job {
                id: row.get(0)?,
                url: row.get(1)?,
                title: row.get(2)?,
                state: row.get(3)?,
                current_stage: row.get(4)?,
                completed_stages: serde_json::from_str(&completed).unwrap_or_default(),
                keyframes: serde_json::from_str(&keyframes).unwrap_or_default(),
                created_at: row.get(7)?,
                updated_at: row.get(8)?,
                error_message: row.get(9)?,
                notes_path: row.get(10)?,
                stage_pct: row.get(11)?,
            })
        }).ok()
    }

    pub fn update_job(&self, job: &Job) {
        let conn = self.conn.lock().unwrap();
        conn.execute(
            "UPDATE jobs SET state=?2, current_stage=?3, completed_stages=?4, keyframes=?5, error_message=?6, notes_path=?7, stage_pct=?8, updated_at=?9 WHERE id=?1",
            params![
                job.id, job.state, job.current_stage,
                serde_json::to_string(&job.completed_stages).unwrap(),
                serde_json::to_string(&job.keyframes).unwrap(),
                job.error_message, job.notes_path, job.stage_pct, job.updated_at
            ],
        ).unwrap();
    }

    pub fn update_title(&self, id: &str, title: &str, now: i64) {
        let conn = self.conn.lock().unwrap();
        conn.execute("UPDATE jobs SET title=?2, updated_at=?3 WHERE id=?1", params![id, title, now]).unwrap();
    }

    pub fn update_stage_pct(&self, id: &str, pct: i32, now: i64) {
        let conn = self.conn.lock().unwrap();
        conn.execute("UPDATE jobs SET stage_pct=?2, updated_at=?3 WHERE id=?1", params![id, pct, now]).unwrap();
    }

    pub fn delete_job(&self, id: &str) {
        let conn = self.conn.lock().unwrap();
        conn.execute("DELETE FROM jobs WHERE id=?1", params![id]).unwrap();
    }

    pub fn reset_running_to_paused(&self) {
        let conn = self.conn.lock().unwrap();
        let now = now_ms();
        conn.execute(
            "UPDATE jobs SET state='paused', updated_at=?1 WHERE state IN ('running', 'waiting')",
            params![now],
        ).unwrap();
    }
}

pub fn now_ms() -> i64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_millis() as i64
}
