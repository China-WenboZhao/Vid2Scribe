use serde::{Deserialize, Serialize};
use std::fs;
use std::path::PathBuf;

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ApiKeys {
    #[serde(default)]
    pub anthropic: Option<String>,
    #[serde(default)]
    pub openai: Option<String>,
    #[serde(default)]
    pub openrouter: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AppSettings {
    #[serde(default)]
    pub skip_slides_review: bool,
    #[serde(default = "default_backend")]
    pub preferred_ai_backend: String,
    #[serde(default)]
    pub api_keys: ApiKeys,
    #[serde(default)]
    pub export_directory: String,
    #[serde(default = "default_export_format")]
    pub quick_export_format: String,
    #[serde(default = "default_browser")]
    pub browser_for_cookies: String,
}

fn default_backend() -> String { "auto".to_string() }
fn default_export_format() -> String { "md".to_string() }
fn default_browser() -> String { "chrome".to_string() }

impl Default for AppSettings {
    fn default() -> Self {
        Self {
            skip_slides_review: false,
            preferred_ai_backend: default_backend(),
            api_keys: ApiKeys { anthropic: None, openai: None, openrouter: None },
            export_directory: String::new(),
            quick_export_format: default_export_format(),
            browser_for_cookies: default_browser(),
        }
    }
}

impl Default for ApiKeys {
    fn default() -> Self {
        Self { anthropic: None, openai: None, openrouter: None }
    }
}

pub fn load_settings(path: &PathBuf) -> AppSettings {
    match fs::read_to_string(path) {
        Ok(content) => serde_json::from_str(&content).unwrap_or_default(),
        Err(_) => AppSettings::default(),
    }
}

pub fn save_settings(path: &PathBuf, settings: &AppSettings) {
    let dir = path.parent().unwrap();
    fs::create_dir_all(dir).ok();
    let json = serde_json::to_string_pretty(settings).unwrap();
    let tmp = path.with_extension("tmp");
    fs::write(&tmp, &json).unwrap();
    fs::rename(&tmp, path).unwrap();
}
