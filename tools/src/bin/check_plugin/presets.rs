use crate::{read, Checker};
use std::collections::HashMap;

const TOKENS: [&str; 15] = [
    "bg-canvas", "bg-surface", "bg-raised", "text-primary", "text-secondary", "border-subtle", "border-strong",
    "color-primary", "on-primary", "color-accent", "color-success", "color-warning", "color-danger", "on-danger",
    "focus-ring",
];

/// (foreground, background, minimum ratio), as the table in presets.md §2 states them.
const PAIRS: [(&str, &str, f64); 24] = [
    ("text-primary", "bg-canvas", 4.5),
    ("text-primary", "bg-surface", 4.5),
    ("text-primary", "bg-raised", 4.5),
    ("text-secondary", "bg-canvas", 4.5),
    ("text-secondary", "bg-surface", 4.5),
    ("text-secondary", "bg-raised", 4.5),
    ("on-primary", "color-primary", 4.5),
    ("on-danger", "color-danger", 4.5),
    ("color-primary", "bg-surface", 4.5),
    ("color-primary", "bg-raised", 4.5),
    ("color-success", "bg-surface", 4.5),
    ("color-success", "bg-raised", 4.5),
    ("color-warning", "bg-surface", 4.5),
    ("color-warning", "bg-raised", 4.5),
    ("color-danger", "bg-surface", 4.5),
    ("color-danger", "bg-raised", 4.5),
    ("border-strong", "bg-canvas", 3.0),
    ("border-strong", "bg-surface", 3.0),
    ("border-strong", "bg-raised", 3.0),
    ("focus-ring", "bg-canvas", 3.0),
    ("focus-ring", "bg-surface", 3.0),
    ("focus-ring", "bg-raised", 3.0),
    ("color-accent", "bg-surface", 3.0),
    ("color-accent", "bg-raised", 3.0),
];

pub fn luminance(hex: &str) -> Option<f64> {
    let h = hex.strip_prefix('#')?;
    if h.len() != 6 || !h.bytes().all(|b| b.is_ascii_hexdigit()) {
        return None;
    }
    let channel = |i: usize| -> Option<f64> {
        let c = u8::from_str_radix(&h[i..i + 2], 16).ok()? as f64 / 255.0;
        Some(if c <= 0.04045 { c / 12.92 } else { ((c + 0.055) / 1.055).powf(2.4) })
    };
    Some(0.2126 * channel(0)? + 0.7152 * channel(2)? + 0.0722 * channel(4)?)
}

pub fn contrast(a: &str, b: &str) -> Option<f64> {
    let (x, y) = (luminance(a)?, luminance(b)?);
    Some((x.max(y) + 0.05) / (x.min(y) + 0.05))
}

fn declarations(block: &str) -> HashMap<String, String> {
    block
        .split(';')
        .filter_map(|d| {
            let (k, v) = d.split_once(':')?;
            Some((k.trim().trim_start_matches("--").to_string(), v.trim().to_string()))
        })
        .collect()
}

pub fn problems(css: &str) -> Vec<String> {
    let mut out = Vec::new();
    for (theme, selector) in [("light", ":root {"), ("dark", "[data-theme=\"dark\"] {")] {
        let mut lines = css.lines().skip_while(|l| l.trim() != selector);
        let Some(_) = lines.next() else {
            out.push(format!("{theme}: no {selector} block"));
            continue;
        };
        let body: Vec<&str> = lines.take_while(|l| l.trim() != "}").collect();
        let values = declarations(&body.join("\n"));
        let missing: Vec<&str> = TOKENS.iter().copied().filter(|t| !values.contains_key(*t)).collect();
        if !missing.is_empty() {
            out.push(format!("{theme}: missing --{}", missing.join(", --")));
            continue;
        }
        for (fg, bg, min) in PAIRS {
            match contrast(&values[fg], &values[bg]) {
                Some(r) if r + 1e-9 >= min => {}
                Some(r) => out.push(format!("{theme}: --{fg} on --{bg} is {r:.2}:1, under {min}:1")),
                None => out.push(format!("{theme}: --{fg} or --{bg} is not a #rrggbb value")),
            }
        }
    }
    out
}

pub fn check(c: &mut Checker) {
    let path = c.skills().join("ui-ux-design").join("references").join("presets.md");
    let text = read(&path);
    let mut found = 0;
    for section in text.split("\n## ").skip(1) {
        let heading = section.lines().next().unwrap_or_default();
        let fences: Vec<&str> = section.split("```").skip(1).step_by(2).collect();
        let number = heading.split_once('.').and_then(|(n, _)| n.parse::<u32>().ok());
        match number {
            Some(n) if n >= 3 => {}
            None if heading != "Contents" => {
                c.problem(&path, format!("section {heading:?}: a preset heading reads `## N. Name`"));
                continue;
            }
            _ => continue,
        }
        found += 1;
        match fences.as_slice() {
            [code] if code.starts_with("css\n") => {
                for p in problems(code) {
                    c.problem(&path, format!("preset {heading:?}: {p}"));
                }
            }
            _ => c.problem(&path, format!("preset {heading:?}: needs exactly one ```css block")),
        }
    }
    if found == 0 {
        c.problem(&path, "no preset section (## 3. and on) found");
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn contrast_matches_wcag() {
        assert!((contrast("#000000", "#FFFFFF").unwrap() - 21.0).abs() < 1e-6);
        assert!((contrast("#767676", "#FFFFFF").unwrap() - 4.54).abs() < 0.01);
    }

    #[test]
    fn flags_a_weak_pair_and_a_missing_token() {
        let full = TOKENS.iter().map(|t| format!("--{t}: #000000;")).collect::<String>();
        let light = full.replace("--bg-canvas: #000000", "--bg-canvas: #FFFFFF").replace("--bg-surface: #000000", "--bg-surface: #FFFFFF");
        let css = format!(":root {{\n{light}\n}}\n[data-theme=\"dark\"] {{\n--bg-canvas: #0B0D10;\n}}");
        let found = problems(&css);
        assert!(found.iter().any(|p| p.starts_with("light: --on-primary on --color-primary is 1.00:1")), "{found:?}");
        assert!(found.iter().any(|p| p.starts_with("dark: missing --bg-surface")), "{found:?}");
    }

    #[test]
    fn reads_each_theme_by_its_own_selector_line() {
        let full = TOKENS.iter().map(|t| format!("--{t}: #000000;")).collect::<String>();
        let css = format!("[data-theme=\"dark\"] {{\n{full}\n}}\n:root {{\n--bg-canvas: #FFFFFF;\n}}");
        let found = problems(&css);
        assert!(found.iter().any(|p| p.starts_with("light: missing --bg-surface")), "{found:?}");
    }

    #[test]
    fn rejects_a_malformed_hex_without_panicking() {
        assert_eq!(luminance("#a\u{e9}bcd"), None);
        assert_eq!(luminance("#+F0000"), None);
    }
}
