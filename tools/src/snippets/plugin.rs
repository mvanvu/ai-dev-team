//! plugin-update.sh's readers of Claude Code's plugin files, and team-browser.sh's URL quoting and
//! profile setting.

use super::{arg, py};
use serde_json::Value;

fn load(path: &str) -> Result<Value, String> {
    let text = std::fs::read_to_string(path).map_err(|e| py::oserror(&e, path))?;
    serde_json::from_str(&text).map_err(|e| e.to_string())
}

fn fail(msg: &str) -> i32 {
    eprintln!("{msg}");
    1
}

/// `marketplace <known_marketplaces.json> <plugin root>`: the marketplace whose install location is the plugin root
/// (a folder marketplace, read in place). Prints nothing when none is.
pub fn marketplace(args: &[String]) -> i32 {
    let usage = "marketplace <known_marketplaces.json> <plugin root>";
    let (file, root) = match (arg(args, 0, usage), arg(args, 1, usage)) {
        (Ok(f), Ok(r)) => (f, r),
        (Err(c), _) | (_, Err(c)) => return c,
    };
    let Ok(Value::Object(known)) = load(file) else {
        return 0;
    };
    let root = py::realpath(root);
    for (name, entry) in &known {
        let Value::Object(entry) = entry else { break };
        let location = match entry.get("installLocation") {
            None => "",
            Some(Value::String(s)) => s.as_str(),
            Some(_) => break,
        };
        if py::realpath(location) == root {
            println!("{name}");
            break;
        }
    }
    0
}

/// `repo-url <known_marketplaces.json> <marketplace>`: the clone URL (or folder) the marketplace was added from.
pub fn repo_url(args: &[String]) -> i32 {
    let usage = "repo-url <known_marketplaces.json> <marketplace>";
    let (file, name) = match (arg(args, 0, usage), arg(args, 1, usage)) {
        (Ok(f), Ok(n)) => (f, n),
        (Err(c), _) | (_, Err(c)) => return c,
    };
    let known = match load(file) {
        Ok(v @ Value::Object(_)) => v,
        Ok(_) => return fail("AttributeError: not a JSON object"),
        Err(e) => return fail(&e),
    };
    let empty = Value::Object(Default::default());
    let source = known
        .get(name)
        .unwrap_or(&empty)
        .get("source")
        .unwrap_or(&empty);
    if source.get("source").and_then(Value::as_str) == Some("github") {
        match source.get("repo") {
            Some(repo) => println!("https://github.com/{}.git", py::py_str(repo)),
            None => return fail("KeyError: 'repo'"),
        }
    } else if py::truthy(source.get("url")) {
        println!("{}", py::py_str(&source["url"]));
    } else if py::truthy(source.get("path")) {
        println!("{}", py::py_str(&source["path"]));
    }
    0
}

/// `installed-version <installed_plugins.json> <plugin@marketplace> <project dir>`: the version of this project's
/// install, else the user-scope one, else the first.
pub fn installed_version(args: &[String]) -> i32 {
    let usage = "installed-version <installed_plugins.json> <plugin@marketplace> <project dir>";
    let (file, key, here) = match (
        arg(args, 0, usage),
        arg(args, 1, usage),
        arg(args, 2, usage),
    ) {
        (Ok(f), Ok(k), Ok(h)) => (f, k, h),
        (Err(c), _, _) | (_, Err(c), _) | (_, _, Err(c)) => return c,
    };
    let installed = match load(file) {
        Ok(v) => v,
        Err(e) => return fail(&e),
    };
    let Some(entries) = installed
        .get("plugins")
        .and_then(|p| p.get(key))
        .and_then(Value::as_array)
    else {
        return fail(&format!("KeyError: {}", py::repr(key)));
    };
    let here = py::realpath(here);
    let project: Vec<&Value> = entries
        .iter()
        .filter(|e| {
            py::truthy(e.get("projectPath"))
                && e["projectPath"]
                    .as_str()
                    .is_some_and(|p| py::realpath(p) == here)
        })
        .collect();
    let user: Vec<&Value> = entries
        .iter()
        .filter(|e| e.get("scope").and_then(Value::as_str) == Some("user"))
        .collect();
    let pick = if !project.is_empty() {
        project
    } else if !user.is_empty() {
        user
    } else {
        entries.iter().collect()
    };
    match pick.first().and_then(|e| e.get("version")) {
        Some(v) => {
            println!("{}", py::py_str(v));
            0
        }
        None => fail("no version recorded"),
    }
}

/// `url-quote <url>`: percent-encodes what a DevTools `json/new?<url>` request cannot carry, keeping `:/?=&%@+,;~`.
pub fn url_quote(args: &[String]) -> i32 {
    let url = match arg(args, 0, "url-quote <url>") {
        Ok(u) => u,
        Err(c) => return c,
    };
    let mut out = String::with_capacity(url.len());
    for &b in url.as_bytes() {
        if b.is_ascii_alphanumeric() || b"_.-~:/?=&%@+,;".contains(&b) {
            out.push(b as char);
        } else {
            out.push_str(&format!("%{b:02X}"));
        }
    }
    println!("{out}");
    0
}

/// `keep-session <Preferences>`: sets "Continue where you left off" in a stopped Chrome profile, the setting under
/// which Chrome keeps session cookies. A file it cannot read as that JSON is left as it is.
pub fn keep_session(args: &[String]) -> i32 {
    let path = match arg(args, 0, "keep-session <Preferences>") {
        Ok(p) => p,
        Err(c) => return c,
    };
    let mut prefs = if std::path::Path::new(path).exists() {
        match load(path) {
            Ok(v) => v,
            Err(e) => return fail(&e),
        }
    } else {
        Value::Object(Default::default())
    };
    let session = prefs
        .as_object_mut()
        .map(|p| p.entry("session").or_insert_with(|| Value::Object(Default::default())));
    let Some(Value::Object(session)) = session else {
        return fail("not a Chrome Preferences file");
    };
    if session.insert("restore_on_startup".into(), 1.into()) == Some(1.into()) {
        return 0;
    }
    let tmp = format!("{path}.{}.tmp", std::process::id());
    let written = std::fs::write(&tmp, prefs.to_string()).and_then(|()| std::fs::rename(&tmp, path));
    if let Err(e) = written {
        let _ = std::fs::remove_file(&tmp);
        return fail(&py::oserror(&e, path));
    }
    0
}
