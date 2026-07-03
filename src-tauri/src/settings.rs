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

#[cfg(test)]
mod tests {
    use super::*;

    fn temp_settings_path() -> PathBuf {
        let mut path = std::env::temp_dir();
        path.push(format!("vid2scribe_settings_test_{}.json", uuid::Uuid::new_v4()));
        path
    }

    #[test]
    fn test_default_settings() {
        let settings = AppSettings::default();
        assert!(!settings.skip_slides_review);
        assert_eq!(settings.preferred_ai_backend, "auto");
        assert!(settings.api_keys.anthropic.is_none());
        assert!(settings.api_keys.openai.is_none());
        assert!(settings.api_keys.openrouter.is_none());
        assert_eq!(settings.export_directory, "");
        assert_eq!(settings.quick_export_format, "md");
        assert_eq!(settings.browser_for_cookies, "chrome");
    }

    #[test]
    fn test_save_and_load_roundtrip() {
        let path = temp_settings_path();
        let settings = AppSettings {
            skip_slides_review: true,
            preferred_ai_backend: "openai".to_string(),
            api_keys: ApiKeys {
                anthropic: Some("sk-ant-test".to_string()),
                openai: None,
                openrouter: None,
            },
            export_directory: "/tmp/export".to_string(),
            quick_export_format: "pdf".to_string(),
            browser_for_cookies: "firefox".to_string(),
        };

        save_settings(&path, &settings);
        let loaded = load_settings(&path);

        assert_eq!(loaded.skip_slides_review, true);
        assert_eq!(loaded.preferred_ai_backend, "openai");
        assert_eq!(loaded.api_keys.anthropic.as_deref(), Some("sk-ant-test"));
        assert!(loaded.api_keys.openai.is_none());
        assert_eq!(loaded.export_directory, "/tmp/export");
        assert_eq!(loaded.quick_export_format, "pdf");
        assert_eq!(loaded.browser_for_cookies, "firefox");

        std::fs::remove_file(&path).ok();
    }

    #[test]
    fn test_load_missing_file_returns_default() {
        let path = PathBuf::from("/tmp/vid2scribe_nonexistent_file_99999.json");
        let settings = load_settings(&path);
        assert_eq!(settings.preferred_ai_backend, "auto");
        assert_eq!(settings.quick_export_format, "md");
    }

    #[test]
    fn test_load_corrupt_file_returns_default() {
        let path = temp_settings_path();
        fs::write(&path, "this is not valid json {{{").unwrap();

        let settings = load_settings(&path);
        assert_eq!(settings.preferred_ai_backend, "auto");
        assert_eq!(settings.quick_export_format, "md");
        assert!(!settings.skip_slides_review);

        std::fs::remove_file(&path).ok();
    }

    #[test]
    fn test_partial_json_uses_defaults() {
        let path = temp_settings_path();
        // Only provide one field; the rest should use serde defaults
        fs::write(&path, r#"{"skipSlidesReview": true}"#).unwrap();

        let settings = load_settings(&path);
        assert!(settings.skip_slides_review);
        // These should be defaults
        assert_eq!(settings.preferred_ai_backend, "auto");
        assert_eq!(settings.quick_export_format, "md");
        assert_eq!(settings.browser_for_cookies, "chrome");
        assert_eq!(settings.export_directory, "");

        std::fs::remove_file(&path).ok();
    }
}
