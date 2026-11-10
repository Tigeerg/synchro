//! Pure helpers for the device-settings capability checkboxes.
//!
//! Kept free of Slint/file I/O so the selection logic is unit-testable: which
//! ids make sensible defaults, which of a raw selection survive the server
//! catalog, and how the selection reads back as a human string.

use crate::http::Capability;

/// Capability ids offered by default (Task A added local voice to MCP; the
/// agent already advertises `code.compile` on its own). Ids are only kept
/// when present in the catalog *and* currently available.
pub fn default_selection(catalog: &[Capability]) -> Vec<String> {
    const DEFAULTS: &[&str] = &[
        "speech.stt",
        "speech.tts",
        "audio.preprocess",
        "code.compile",
    ];
    DEFAULTS
        .iter()
        .filter(|id| catalog.iter().any(|c| c.id == **id && c.available))
        .map(|s| s.to_string())
        .collect()
}

/// Keep only selected ids that exist in the catalog and are available, in
/// catalog order, with no duplicates. Unknown or unavailable ids are dropped.
pub fn sanitize_selection(catalog: &[Capability], selected: &[String]) -> Vec<String> {
    let mut seen: Vec<String> = Vec::new();
    for cap in catalog {
        if cap.available && selected.iter().any(|id| id == &cap.id) && !seen.contains(&cap.id) {
            seen.push(cap.id.clone());
        }
    }
    seen
}

/// Human-readable summary of the current selection for the status line.
pub fn describe_selection(selected: &[String]) -> String {
    if selected.is_empty() {
        "Не выбрано — агент объявит только code.compile".to_string()
    } else {
        format!("Будет объявлено: {}", selected.join(", "))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn cap(id: &str, available: bool) -> Capability {
        Capability {
            id: id.to_string(),
            name: id.to_string(),
            description: String::new(),
            available,
        }
    }

    #[test]
    fn defaults_only_keep_available_catalog_ids() {
        // `audio.preprocess` is not in the catalog at all -> dropped; an
        // unavailable default is dropped even when present.
        let catalog = [
            cap("speech.stt", true),
            cap("speech.tts", true),
            cap("code.compile", false),
            cap("chat", true),
        ];
        let sel = default_selection(&catalog);
        assert_eq!(sel, vec!["speech.stt", "speech.tts"]);
    }

    #[test]
    fn sanitize_drops_unknown_unavailable_and_duplicates() {
        let catalog = [
            cap("speech.stt", true),
            cap("speech.tts", false),
            cap("code.compile", true),
        ];
        let sel = sanitize_selection(
            &catalog,
            &[
                "nope".to_string(),
                "speech.tts".to_string(),
                "code.compile".to_string(),
                "code.compile".to_string(),
                "speech.stt".to_string(),
            ],
        );
        assert_eq!(sel, vec!["speech.stt", "code.compile"]);
    }

    #[test]
    fn describe_marks_empty_and_lists_selected() {
        assert_eq!(
            describe_selection(&[]),
            "Не выбрано — агент объявит только code.compile"
        );
        assert_eq!(
            describe_selection(&["speech.stt".into(), "speech.tts".into()]),
            "Будет объявлено: speech.stt, speech.tts"
        );
    }
}
