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

const CURRENT_SCHEMA_VERSION: i32 = 1;

impl Database {
    pub fn open(path: &Path) -> Self {
        let conn = Connection::open(path).expect("Failed to open database");
        conn.execute_batch("PRAGMA journal_mode=WAL;").unwrap();
        Self::migrate(&conn);
        Self { conn: Mutex::new(conn) }
    }

    fn migrate(conn: &Connection) {
        let version: i32 = conn
            .pragma_query_value(None, "user_version", |row| row.get(0))
            .unwrap_or(0);

        if version < 1 {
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
        }

        // Future migrations go here:
        // if version < 2 { conn.execute_batch("ALTER TABLE jobs ADD COLUMN ...;").unwrap(); }

        if version < CURRENT_SCHEMA_VERSION {
            conn.pragma_update(None, "user_version", CURRENT_SCHEMA_VERSION).unwrap();
        }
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

    pub fn mark_running_as_error(&self, message: &str) {
        let conn = self.conn.lock().unwrap();
        let now = now_ms();
        conn.execute(
            "UPDATE jobs SET state='error', error_message=?1, updated_at=?2 WHERE state IN ('running', 'waiting')",
            params![message, now],
        ).unwrap();
    }
}

pub fn now_ms() -> i64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_millis() as i64
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    fn temp_db_path() -> PathBuf {
        let mut path = std::env::temp_dir();
        path.push(format!("vid2scribe_test_{}.db", uuid::Uuid::new_v4()));
        path
    }

    fn make_job(id: &str, created_at: i64) -> Job {
        Job {
            id: id.to_string(),
            url: format!("https://example.com/{}", id),
            title: format!("Job {}", id),
            state: "running".to_string(),
            current_stage: Some("download".to_string()),
            completed_stages: vec![],
            keyframes: vec![],
            created_at,
            updated_at: created_at,
            error_message: None,
            notes_path: None,
            stage_pct: 0,
        }
    }

    #[test]
    fn test_open_creates_table() {
        let path = temp_db_path();
        let db = Database::open(&path);
        let jobs = db.get_all_jobs();
        assert!(jobs.is_empty());
        std::fs::remove_file(&path).ok();
    }

    #[test]
    fn test_insert_and_get_job() {
        let path = temp_db_path();
        let db = Database::open(&path);
        let job = make_job("abc123", 1000);
        db.insert_job(&job);

        let fetched = db.get_job("abc123");
        assert!(fetched.is_some());
        let fetched = fetched.unwrap();
        assert_eq!(fetched.id, "abc123");
        assert_eq!(fetched.url, "https://example.com/abc123");
        assert_eq!(fetched.title, "Job abc123");
        assert_eq!(fetched.state, "running");
        assert_eq!(fetched.created_at, 1000);
        std::fs::remove_file(&path).ok();
    }

    #[test]
    fn test_get_all_jobs_ordered_by_created_at() {
        let path = temp_db_path();
        let db = Database::open(&path);
        db.insert_job(&make_job("old", 100));
        db.insert_job(&make_job("mid", 200));
        db.insert_job(&make_job("new", 300));

        let jobs = db.get_all_jobs();
        assert_eq!(jobs.len(), 3);
        // Newest first (DESC order)
        assert_eq!(jobs[0].id, "new");
        assert_eq!(jobs[1].id, "mid");
        assert_eq!(jobs[2].id, "old");
        std::fs::remove_file(&path).ok();
    }

    #[test]
    fn test_update_job() {
        let path = temp_db_path();
        let db = Database::open(&path);
        let mut job = make_job("j1", 1000);
        db.insert_job(&job);

        job.state = "completed".to_string();
        job.current_stage = None;
        job.completed_stages = vec!["download".to_string(), "extract".to_string()];
        job.updated_at = 2000;
        db.update_job(&job);

        let fetched = db.get_job("j1").unwrap();
        assert_eq!(fetched.state, "completed");
        assert!(fetched.current_stage.is_none());
        assert_eq!(fetched.completed_stages, vec!["download", "extract"]);
        assert_eq!(fetched.updated_at, 2000);
        std::fs::remove_file(&path).ok();
    }

    #[test]
    fn test_update_title() {
        let path = temp_db_path();
        let db = Database::open(&path);
        db.insert_job(&make_job("j1", 1000));

        db.update_title("j1", "New Title", 2000);

        let fetched = db.get_job("j1").unwrap();
        assert_eq!(fetched.title, "New Title");
        assert_eq!(fetched.updated_at, 2000);
        std::fs::remove_file(&path).ok();
    }

    #[test]
    fn test_update_stage_pct() {
        let path = temp_db_path();
        let db = Database::open(&path);
        db.insert_job(&make_job("j1", 1000));

        db.update_stage_pct("j1", 75, 2000);

        let fetched = db.get_job("j1").unwrap();
        assert_eq!(fetched.stage_pct, 75);
        assert_eq!(fetched.updated_at, 2000);
        std::fs::remove_file(&path).ok();
    }

    #[test]
    fn test_delete_job() {
        let path = temp_db_path();
        let db = Database::open(&path);
        db.insert_job(&make_job("j1", 1000));
        assert!(db.get_job("j1").is_some());

        db.delete_job("j1");
        assert!(db.get_job("j1").is_none());
        std::fs::remove_file(&path).ok();
    }

    #[test]
    fn test_reset_running_to_paused() {
        let path = temp_db_path();
        let db = Database::open(&path);

        let mut running_job = make_job("r1", 1000);
        running_job.state = "running".to_string();
        db.insert_job(&running_job);

        let mut waiting_job = make_job("w1", 1100);
        waiting_job.state = "waiting".to_string();
        db.insert_job(&waiting_job);

        let mut completed_job = make_job("c1", 1200);
        completed_job.state = "completed".to_string();
        db.insert_job(&completed_job);

        db.reset_running_to_paused();

        assert_eq!(db.get_job("r1").unwrap().state, "paused");
        assert_eq!(db.get_job("w1").unwrap().state, "paused");
        assert_eq!(db.get_job("c1").unwrap().state, "completed");
        std::fs::remove_file(&path).ok();
    }

    #[test]
    fn test_mark_running_as_error() {
        let path = temp_db_path();
        let db = Database::open(&path);

        let mut running_job = make_job("r1", 1000);
        running_job.state = "running".to_string();
        db.insert_job(&running_job);

        let mut waiting_job = make_job("w1", 1100);
        waiting_job.state = "waiting".to_string();
        db.insert_job(&waiting_job);

        let mut paused_job = make_job("p1", 1200);
        paused_job.state = "paused".to_string();
        db.insert_job(&paused_job);

        db.mark_running_as_error("something went wrong");

        let r1 = db.get_job("r1").unwrap();
        assert_eq!(r1.state, "error");
        assert_eq!(r1.error_message.as_deref(), Some("something went wrong"));

        let w1 = db.get_job("w1").unwrap();
        assert_eq!(w1.state, "error");
        assert_eq!(w1.error_message.as_deref(), Some("something went wrong"));

        // Paused job should be untouched
        assert_eq!(db.get_job("p1").unwrap().state, "paused");
        std::fs::remove_file(&path).ok();
    }

    #[test]
    fn test_migration_idempotent() {
        let path = temp_db_path();

        // Open and insert a job
        let db = Database::open(&path);
        db.insert_job(&make_job("j1", 1000));
        drop(db);

        // Re-open the same DB (runs migration again)
        let db2 = Database::open(&path);
        let jobs = db2.get_all_jobs();
        assert_eq!(jobs.len(), 1);
        assert_eq!(jobs[0].id, "j1");
        std::fs::remove_file(&path).ok();
    }
}
