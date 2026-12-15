//! `golden-diff`: compares changed golden / snapshot images with their base version (GOLDEN-1), or built screenshots
//! with their design-source references (`--pair`). Reads and writes PNG itself; see `HELP` for the contract.

use crate::snippets::py;
use fancy_regex::Regex;
use std::collections::BTreeMap;
use std::io::Write;
use std::process::Command;

const HELP: &str = "\
Compare changed golden / snapshot images with their base version (GOLDEN-1).

Usage (from the project root):
  $TEAM_BIN/tool golden-diff --base <rev> [--out <dir>] [--expect-unchanged <glob>]... [--] [paths...]
  $TEAM_BIN/tool golden-diff --pair <reference_dir> [--pair-map <file>] [--out <dir>] <build_dir>

Without paths, every changed *.png between <rev> and the working tree is compared. For each image it
prints the share of changed pixels, whether the size changed, and the bounding box of the change. Images
are grouped by screen (the file name without its size / theme / scale suffixes); each group gets one
contact sheet in <out> (default .ai-dev-team/workspace/qa-artifacts/golden-diff/) with one row per image:
old | new | changed pixels in red. The reviewer opens every sheet and the full-size pair of each image
the summary flags.

Flags in the summary:
  UNEXPECTED  an image matching --expect-unchanged changed (print layouts, other apps' screens)
  SIZE        the image size changed (layout moved, not only colour or shape)
  OUTLIER     its changed share is far above the median of its group (one state differs from its siblings)
  NEW / GONE  the image did not exist at <rev> / no longer exists
  SKIP        the image could not be read (interlaced, below 8 bits per channel, a broken file); counts as flagged

Reads 8-bit and 16-bit non-interlaced PNGs (16-bit compared on the high byte).
Exit: 0 nothing flagged, 1 flags found, 2 bad arguments, 64 usage error.

Pair mode (--pair): compares built screenshots (<build_dir>) with reference images (<reference_dir>: the
approved design-source screenshots). Files are matched by file-name stem, or by a --pair-map file
with one `build_stem reference_stem` per line (blank lines and # comments ignored; unmapped stems still match
by name). Each pair gets one row on its screen's contact sheet in <out> (default
.ai-dev-team/workspace/qa-artifacts/golden-pair/): reference left, build right, both scaled to the same
height (nearest neighbour). For each pair it prints both names, both sizes and a coarse difference score (mean
absolute difference in percent after scaling both to 64 px high, greyscale; 0 = same, a high score means look
first), then the unmatched files of both sides. Pair mode never decides pass or fail: the reviewer opens the
sheets. PNG only: JPEG and WebP files are listed as SKIP.
Exit: 0, or 64 when a directory is missing or empty or the map cannot be read.
";

const USAGE: &str =
    "usage: golden-diff [-h] [--base BASE] [--out OUT] [--expect-unchanged EXPECT_UNCHANGED]
                   [--pair REFERENCE_DIR] [--pair-map FILE] [paths ...]";

const THUMB: usize = 220;
const PAIR_H: usize = 640;
const PAIR_MAX_W: usize = 900;
const SCORE_H: usize = 64;
const WHITE: [u8; 3] = [255, 255, 255];

type Rgba = [u8; 4];
type Rgb = [u8; 3];

/// A decoded image: width, height and RGBA pixels row by row.
struct Image {
    w: usize,
    h: usize,
    px: Vec<Rgba>,
}

impl Image {
    fn at(&self, x: usize, y: usize) -> Rgba {
        self.px[y * self.w + x]
    }
}

fn be32(b: &[u8]) -> u32 {
    u32::from_be_bytes([b[0], b[1], b[2], b[3]])
}

fn inflate_error(status: miniz_oxide::inflate::TINFLStatus) -> String {
    use miniz_oxide::inflate::TINFLStatus as S;
    match status {
        S::FailedCannotMakeProgress | S::NeedsMoreInput => {
            "Error -5 while decompressing data: incomplete or truncated stream".into()
        }
        S::Adler32Mismatch => "Error -3 while decompressing data: incorrect data check".into(),
        _ => "Error -3 while decompressing data: invalid stream".into(),
    }
}

fn read_png(data: &[u8]) -> Result<Image, String> {
    if data.len() < 8 || data[..8] != *b"\x89PNG\r\n\x1a\n" {
        return Err("not a PNG".into());
    }
    let mut pos = 8;
    let mut idat = Vec::new();
    let (mut plte, mut trns): (Option<&[u8]>, Option<&[u8]>) = (None, None);
    let mut ihdr: Option<(usize, usize, u8, u8, u8)> = None;
    while pos < data.len() {
        if pos + 8 > data.len() {
            return Err("truncated PNG".into());
        }
        let length = be32(&data[pos..]) as usize;
        let kind = &data[pos + 4..pos + 8];
        let start = pos + 8;
        let chunk = &data[start.min(data.len())..start.saturating_add(length).min(data.len())];
        pos = start.saturating_add(length).saturating_add(4);
        match kind {
            b"IHDR" => {
                if chunk.len() != 13 {
                    return Err("bad IHDR chunk".into());
                }
                ihdr = Some((
                    be32(chunk) as usize,
                    be32(&chunk[4..]) as usize,
                    chunk[8],
                    chunk[9],
                    chunk[12],
                ));
            }
            b"PLTE" => plte = Some(chunk),
            b"tRNS" => trns = Some(chunk),
            b"IDAT" => idat.extend_from_slice(chunk),
            b"IEND" => break,
            _ => {}
        }
    }
    let Some((width, height, depth, ctype, interlace)) = ihdr else {
        return Err("None".into());
    };
    if interlace != 0 {
        return Err("interlaced PNG".into());
    }
    let channels = match ctype {
        0 => 1,
        2 => 3,
        3 => 1,
        4 => 2,
        6 => 4,
        other => return Err(other.to_string()),
    };
    if depth != 8 && depth != 16 {
        return Err(format!("unsupported bit depth {depth}"));
    }
    if width == 0 || height == 0 {
        return Err("empty image".into());
    }
    let bpp = channels * depth as usize / 8;
    let stride = width.checked_mul(bpp).ok_or("image too large")?;
    if idat.len() >= 2 && (u16::from(idat[0]) << 8 | u16::from(idat[1])) % 31 != 0 {
        return Err("Error -3 while decompressing data: incorrect header check".into());
    }
    let raw =
        miniz_oxide::inflate::decompress_to_vec_zlib(&idat).map_err(|e| inflate_error(e.status))?;
    if raw.len() < height.saturating_mul(stride + 1) {
        return Err("truncated image data".into());
    }
    let step = depth as usize / 8;
    let mut px = Vec::with_capacity(width * height);
    let mut prev = vec![0u8; stride];
    let mut line = vec![0u8; stride];
    for y in 0..height {
        let i = y * (stride + 1);
        let filter = raw[i];
        line.copy_from_slice(&raw[i + 1..i + 1 + stride]);
        match filter {
            1 => {
                for x in bpp..stride {
                    line[x] = line[x].wrapping_add(line[x - bpp]);
                }
            }
            2 => {
                for x in 0..stride {
                    line[x] = line[x].wrapping_add(prev[x]);
                }
            }
            3 => {
                for x in 0..stride {
                    let left = if x >= bpp { line[x - bpp] as u16 } else { 0 };
                    line[x] = line[x].wrapping_add(((left + prev[x] as u16) >> 1) as u8);
                }
            }
            4 => {
                for x in 0..stride {
                    let a = if x >= bpp { line[x - bpp] as i16 } else { 0 };
                    let b = prev[x] as i16;
                    let c = if x >= bpp { prev[x - bpp] as i16 } else { 0 };
                    let p = a + b - c;
                    let (pa, pb, pc) = ((p - a).abs(), (p - b).abs(), (p - c).abs());
                    let pred = if pa <= pb && pa <= pc {
                        a
                    } else if pb <= pc {
                        b
                    } else {
                        c
                    };
                    line[x] = line[x].wrapping_add(pred as u8);
                }
            }
            _ => {}
        }
        for x in 0..width {
            let s = |k: usize| line[x * bpp + k * step];
            px.push(match ctype {
                0 => [s(0), s(0), s(0), 255],
                4 => [s(0), s(0), s(0), s(1)],
                2 => [s(0), s(1), s(2), 255],
                6 => [s(0), s(1), s(2), s(3)],
                _ => {
                    let idx = s(0) as usize;
                    let plte = plte.ok_or("missing palette")?;
                    let rgb = plte
                        .get(idx * 3..idx * 3 + 3)
                        .ok_or("palette index out of range")?;
                    let alpha = trns.and_then(|t| t.get(idx)).copied().unwrap_or(255);
                    [rgb[0], rgb[1], rgb[2], alpha]
                }
            });
        }
        std::mem::swap(&mut prev, &mut line);
    }
    Ok(Image {
        w: width,
        h: height,
        px,
    })
}

fn crc32(bytes: &[&[u8]]) -> u32 {
    let mut table = [0u32; 256];
    for (n, slot) in table.iter_mut().enumerate() {
        let mut c = n as u32;
        for _ in 0..8 {
            c = if c & 1 != 0 {
                0xedb8_8320 ^ (c >> 1)
            } else {
                c >> 1
            };
        }
        *slot = c;
    }
    let mut crc = 0xffff_ffffu32;
    for part in bytes {
        for &b in *part {
            crc = table[((crc ^ b as u32) & 0xff) as usize] ^ (crc >> 8);
        }
    }
    crc ^ 0xffff_ffff
}

fn write_png(path: &str, width: usize, rows: &[Vec<Rgb>]) -> std::io::Result<()> {
    let mut raw = Vec::with_capacity(rows.len() * (width * 3 + 1));
    for row in rows {
        raw.push(0);
        for p in row {
            raw.extend_from_slice(p);
        }
    }
    let mut out = b"\x89PNG\r\n\x1a\n".to_vec();
    let mut chunk = |kind: &[u8], body: &[u8]| {
        out.extend_from_slice(&(body.len() as u32).to_be_bytes());
        out.extend_from_slice(kind);
        out.extend_from_slice(body);
        out.extend_from_slice(&crc32(&[kind, body]).to_be_bytes());
    };
    let mut ihdr = Vec::with_capacity(13);
    ihdr.extend_from_slice(&(width as u32).to_be_bytes());
    ihdr.extend_from_slice(&(rows.len() as u32).to_be_bytes());
    ihdr.extend_from_slice(&[8, 2, 0, 0, 0]);
    chunk(b"IHDR", &ihdr);
    chunk(
        b"IDAT",
        &miniz_oxide::deflate::compress_to_vec_zlib(&raw, 6),
    );
    chunk(b"IEND", b"");
    std::fs::write(path, out)
}

fn flatten(p: Rgba) -> Rgb {
    let a = p[3] as u32;
    let f = |v: u8| ((v as u32 * a + 255 * (255 - a)) / 255) as u8;
    [f(p[0]), f(p[1]), f(p[2])]
}

fn thumb(img: Option<&Image>) -> Vec<Vec<Rgb>> {
    let grey = [235, 235, 235];
    let Some(img) = img else {
        return vec![vec![grey; THUMB]; THUMB];
    };
    let scale = img.w.max(img.h) as f64 / THUMB as f64;
    (0..THUMB)
        .map(|y| {
            let sy = (y as f64 * scale) as usize;
            (0..THUMB)
                .map(|x| {
                    let sx = (x as f64 * scale) as usize;
                    if sy < img.h && sx < img.w {
                        flatten(img.at(sx, sy))
                    } else {
                        grey
                    }
                })
                .collect()
        })
        .collect()
}

struct Mask {
    w: usize,
    h: usize,
    bits: Vec<bool>,
}

type Bbox = (usize, usize, usize, usize);

fn compare(old: Option<&Image>, new: Option<&Image>) -> (f64, Option<Bbox>, Option<Mask>) {
    let (Some(o), Some(n)) = (old, new) else {
        return (1.0, None, None);
    };
    let (w, h) = (o.w.max(n.w), o.h.max(n.h));
    let mut changed = 0usize;
    let mut bbox: Option<Bbox> = None;
    let mut bits = Vec::with_capacity(w * h);
    for y in 0..h {
        for x in 0..w {
            let a = (y < o.h && x < o.w).then(|| o.at(x, y));
            let b = (y < n.h && x < n.w).then(|| n.at(x, y));
            let diff = a != b;
            bits.push(diff);
            if diff {
                changed += 1;
                bbox = Some(match bbox {
                    Some((x0, y0, x1, y1)) => (x0.min(x), y0.min(y), x1.max(x), y1.max(y)),
                    None => (x, y, x, y),
                });
            }
        }
    }
    (
        changed as f64 / (w * h) as f64,
        bbox,
        Some(Mask { w, h, bits }),
    )
}

fn mask_thumb(mask: Option<&Mask>) -> Vec<Vec<Rgb>> {
    let Some(m) = mask else {
        return vec![vec![[200, 0, 0]; THUMB]; THUMB];
    };
    let scale = m.w.max(m.h) as f64 / THUMB as f64;
    let span = |i: usize| {
        let lo = (i as f64 * scale) as usize;
        (lo, (((i + 1) as f64 * scale) as usize).max(lo + 1))
    };
    (0..THUMB)
        .map(|y| {
            let (y0, y1) = span(y);
            (0..THUMB)
                .map(|x| {
                    let (x0, x1) = span(x);
                    let hit = (y0..y1.min(m.h))
                        .any(|yy| (x0..x1.min(m.w)).any(|xx| m.bits[yy * m.w + xx]));
                    if hit {
                        [220, 30, 30]
                    } else {
                        [250, 250, 250]
                    }
                })
                .collect()
        })
        .collect()
}

fn group_of(path: &str) -> String {
    thread_local! {
        static SUFFIX: Regex = Regex::new(
            r"(?i)([_.-](light|dark|\d+x\d+|\d{3,4}|x?\d(\.\d+)?x?|scale[\d.]+|ts[\d.]+|phone|tablet|desktop))+$",
        )
        .expect("suffix pattern");
    }
    let name = py::splitext(py::basename(path)).0;
    let name = SUFFIX.with(|re| re.replace_all(name, "").into_owned());
    py::join(py::dirname(path), &name)
}

fn sheet_name(group: &str) -> String {
    thread_local! {
        static UNSAFE: Regex = Regex::new(r"[^\w.-]+").expect("sheet pattern");
    }
    UNSAFE.with(|re| re.replace_all(group.trim_matches('/'), "_").into_owned())
}

fn git(args: &[&str]) -> std::process::Output {
    Command::new("git")
        .args(args)
        .output()
        .unwrap_or_else(|_| std::process::Output {
            status: std::process::ExitStatus::default(),
            stdout: Vec::new(),
            stderr: Vec::new(),
        })
}

fn git_ok(args: &[&str]) -> Option<Vec<u8>> {
    let out = Command::new("git").args(args).output().ok()?;
    out.status.success().then_some(out.stdout)
}

#[derive(Default)]
struct Args {
    base: Option<String>,
    out: Option<String>,
    expect_unchanged: Vec<String>,
    pair: Option<String>,
    pair_map: Option<String>,
    paths: Vec<String>,
}

enum Parsed {
    Run(Args),
    Exit(i32),
}

fn usage_error(msg: &str) -> Parsed {
    eprintln!("{USAGE}\ngolden-diff: error: {msg}");
    Parsed::Exit(2)
}

/// argparse semantics: unique prefixes of long options, `--opt=value`, `--` ends the options, and only the first run
/// of positionals is taken (later ones are unrecognized arguments).
fn parse(argv: &[String]) -> Parsed {
    const OPTS: [&str; 6] = [
        "--base",
        "--out",
        "--expect-unchanged",
        "--pair",
        "--pair-map",
        "--help",
    ];
    let negative = |s: &str| {
        let t = &s[1..];
        !t.is_empty()
            && t.parse::<f64>().is_ok()
            && t.bytes().all(|b| b.is_ascii_digit() || b == b'.')
    };
    let is_option = |s: &str| s.starts_with('-') && s != "-" && !negative(s);
    let mut a = Args::default();
    let mut extras: Vec<String> = Vec::new();
    let mut positional_runs = 0;
    let mut in_run = false;
    let mut i = 0;
    let mut rest_positional = false;
    while i < argv.len() {
        let tok = &argv[i];
        if !rest_positional && tok == "--" {
            rest_positional = true;
            i += 1;
            continue;
        }
        if rest_positional || !is_option(tok) {
            if !in_run {
                positional_runs += 1;
                in_run = true;
            }
            if positional_runs == 1 {
                a.paths.push(tok.clone());
            } else {
                extras.push(tok.clone());
            }
            i += 1;
            continue;
        }
        in_run = false;
        if tok == "-h" {
            print!("{USAGE}\n\n{HELP}");
            return Parsed::Exit(0);
        }
        let (name, inline) = match tok.split_once('=') {
            Some((n, v)) if n.starts_with("--") => (n, Some(v.to_string())),
            _ => (tok.as_str(), None),
        };
        let opt = if OPTS.contains(&name) {
            name
        } else if name.starts_with("--") && name.len() > 2 {
            let hits: Vec<&str> = OPTS
                .iter()
                .copied()
                .filter(|o| o.starts_with(name))
                .collect();
            match hits.len() {
                0 => {
                    extras.push(tok.clone());
                    i += 1;
                    continue;
                }
                1 => hits[0],
                _ => {
                    return usage_error(&format!(
                        "ambiguous option: {name} could match {}",
                        hits.join(", ")
                    ))
                }
            }
        } else {
            extras.push(tok.clone());
            i += 1;
            continue;
        };
        if opt == "--help" {
            print!("{USAGE}\n\n{HELP}");
            return Parsed::Exit(0);
        }
        let value = match inline {
            Some(v) => v,
            None => match argv.get(i + 1) {
                Some(v) if !is_option(v) && v != "--" => {
                    i += 1;
                    v.clone()
                }
                _ => return usage_error(&format!("argument {opt}: expected one argument")),
            },
        };
        match opt {
            "--base" => a.base = Some(value),
            "--out" => a.out = Some(value),
            "--expect-unchanged" => a.expect_unchanged.push(value),
            "--pair" => a.pair = Some(value),
            _ => a.pair_map = Some(value),
        }
        i += 1;
    }
    if !extras.is_empty() {
        return usage_error(&format!("unrecognized arguments: {}", extras.join(" ")));
    }
    Parsed::Run(a)
}

pub fn run(argv: &[String]) -> i32 {
    let mut args = match parse(argv) {
        Parsed::Run(a) => a,
        Parsed::Exit(code) => return code,
    };
    if args.pair.as_deref().is_some_and(|p| !p.is_empty()) {
        if args.out.as_deref().is_none_or(str::is_empty) {
            args.out = Some(".ai-dev-team/workspace/qa-artifacts/golden-pair".into());
        }
        return pair_mode(&args);
    }
    let Some(base) = args.base.clone().filter(|b| !b.is_empty()) else {
        eprintln!("golden-diff: --base <rev> or --pair <reference_dir> is required");
        return 64;
    };
    if args.out.as_deref().is_none_or(str::is_empty) {
        args.out = Some(".ai-dev-team/workspace/qa-artifacts/golden-diff".into());
    }
    base_mode(&args, &base)
}

fn split_names(raw: &[u8]) -> Vec<String> {
    raw.split(|&b| b == 0)
        .filter(|n| !n.is_empty())
        .map(|n| String::from_utf8_lossy(n).into_owned())
        .collect()
}

fn make_out(out: &str) -> bool {
    match std::fs::create_dir_all(out) {
        Ok(()) => true,
        Err(e) => {
            eprintln!("golden-diff: cannot create {}", py::oserror(&e, out));
            false
        }
    }
}

struct Item {
    file: String,
    old: Option<Image>,
    new: Option<Image>,
    share: f64,
    bbox: Option<Bbox>,
    mask: Option<Mask>,
    size: bool,
}

fn base_mode(args: &Args, base: &str) -> i32 {
    let out_dir = args.out.as_deref().unwrap_or_default();
    if git_ok(&["rev-parse", "--verify", "--quiet", base]).is_none() {
        eprintln!("golden-diff: unknown base {base}");
        return 64;
    }
    let scope: Vec<&str> = if args.paths.is_empty() {
        vec!["."]
    } else {
        args.paths.iter().map(String::as_str).collect()
    };
    let names = |cmd: &[&str]| {
        let mut full: Vec<&str> = cmd.to_vec();
        full.extend(["-z", "--"]);
        full.extend(scope.iter().copied());
        split_names(&git(&full).stdout)
    };
    let mut files: Vec<String> = names(&["diff", "--name-only", "--relative", base])
        .into_iter()
        .chain(names(&["ls-files", "--others", "--exclude-standard"]))
        .filter(|f| {
            f.to_lowercase().ends_with(".png") && !format!("/{f}").contains("/.ai-dev-team/")
        })
        .collect();
    files.sort();
    files.dedup();
    if !make_out(out_dir) {
        return 1;
    }
    let stdout = std::io::stdout();
    let mut so = stdout.lock();
    let mut results: BTreeMap<String, Vec<Item>> = BTreeMap::new();
    let mut flagged = 0usize;
    for f in files {
        let old = match git_ok(&["show", &format!("{base}:./{f}")]) {
            Some(blob) => match read_png(&blob) {
                Ok(img) => Some(img),
                Err(e) => {
                    let _ = writeln!(
                        so,
                        "SKIP {f}: cannot read ({e}); flagged: compare this image by hand"
                    );
                    flagged += 1;
                    continue;
                }
            },
            None => None,
        };
        let new = if std::path::Path::new(&f).exists() {
            match std::fs::read(&f)
                .map_err(|e| py::oserror(&e, &f))
                .and_then(|d| read_png(&d))
            {
                Ok(img) => Some(img),
                Err(e) => {
                    let _ = writeln!(
                        so,
                        "SKIP {f}: cannot read ({e}); flagged: compare this image by hand"
                    );
                    flagged += 1;
                    continue;
                }
            }
        } else {
            None
        };
        let (share, bbox, mask) = compare(old.as_ref(), new.as_ref());
        let size = matches!((&old, &new), (Some(o), Some(n)) if (o.w, o.h) != (n.w, n.h));
        results.entry(group_of(&f)).or_default().push(Item {
            file: f,
            old,
            new,
            share,
            bbox,
            mask,
            size,
        });
    }
    for (group, items) in &results {
        let mut shares: Vec<f64> = items.iter().map(|i| i.share).collect();
        shares.sort_by(|a, b| a.total_cmp(b));
        let median = shares[shares.len() / 2];
        let mut rows: Vec<Vec<Rgb>> = Vec::new();
        for it in items {
            let mut flags = Vec::new();
            if it.old.is_none() {
                flags.push("NEW");
            }
            if it.new.is_none() {
                flags.push("GONE");
            }
            if args
                .expect_unchanged
                .iter()
                .any(|p| py::fnmatch(&it.file, p))
            {
                flags.push("UNEXPECTED");
            }
            if it.size {
                flags.push("SIZE");
            }
            if items.len() >= 3 && it.share > (3.0 * median).max(median + 0.05) {
                flags.push("OUTLIER");
            }
            if !flags.is_empty() {
                flagged += 1;
            }
            let shown = if flags.is_empty() {
                "-".to_string()
            } else {
                flags.join(" ")
            };
            let bbox = it
                .bbox
                .map(|(a, b, c, d)| format!("  box=({a}, {b}, {c}, {d})"))
                .unwrap_or_default();
            let _ = writeln!(
                so,
                "{:6.2}%  {:<18} {}{}",
                it.share * 100.0,
                shown,
                it.file,
                bbox
            );
            let parts = [
                thumb(it.old.as_ref()),
                thumb(it.new.as_ref()),
                mask_thumb(it.mask.as_ref()),
            ];
            for y in 0..THUMB {
                let mut row = Vec::with_capacity(3 * (THUMB + 6));
                for part in &parts {
                    row.extend_from_slice(&part[y]);
                    row.extend_from_slice(&[WHITE; 6]);
                }
                rows.push(row);
            }
            rows.extend(std::iter::repeat_n(vec![WHITE; 3 * (THUMB + 6)], 6));
        }
        let sheet = py::join(out_dir, &format!("{}.png", sheet_name(group)));
        if let Err(e) = write_png(&sheet, 3 * (THUMB + 6), &rows) {
            eprintln!("golden-diff: cannot write {}", py::oserror(&e, &sheet));
            return 1;
        }
        let _ = writeln!(
            so,
            "sheet {sheet} ({} images, median {:.2}%)",
            items.len(),
            median * 100.0
        );
    }
    let total: usize = results.values().map(Vec::len).sum();
    let _ = writeln!(
        so,
        "summary: {total} images, {} sheets, {flagged} flagged (built-in PNG reader)",
        results.len()
    );
    i32::from(flagged > 0)
}

fn scaled(img: &Image, width: usize, height: usize) -> Vec<Vec<Rgb>> {
    (0..height)
        .map(|y| {
            let sy = (img.h - 1).min(y * img.h / height);
            (0..width)
                .map(|x| flatten(img.at((img.w - 1).min(x * img.w / width), sy)))
                .collect()
        })
        .collect()
}

fn pair_size(a: (usize, usize), b: (usize, usize)) -> (usize, [usize; 2]) {
    let widths = |height: usize| {
        [a, b].map(|(w, h)| py::round_half_even((w * height) as f64 / h as f64).max(1) as usize)
    };
    let mut height = PAIR_H.min(a.1.max(b.1));
    let mut ws = widths(height);
    let widest = ws[0].max(ws[1]);
    if widest > PAIR_MAX_W {
        height = (height * PAIR_MAX_W / widest).max(1);
        ws = widths(height);
    }
    (height, ws)
}

fn pair_score(reference: &Image, build: &Image) -> f64 {
    let width = py::round_half_even((build.w * SCORE_H) as f64 / build.h as f64).max(1) as usize;
    let grey = |img: &Image| -> Vec<i64> {
        scaled(img, width, SCORE_H)
            .into_iter()
            .flatten()
            .map(|[r, g, b]| (299 * r as i64 + 587 * g as i64 + 114 * b as i64) / 1000)
            .collect()
    };
    let (ga, gb) = (grey(reference), grey(build));
    let sum: i64 = ga.iter().zip(&gb).map(|(x, y)| (x - y).abs()).sum();
    sum as f64 * 100.0 / (255 * ga.len()) as f64
}

/// Image files of a folder by stem, in name order; the first name of a stem wins.
fn listing(folder: &str, so: &mut impl Write) -> Vec<(String, String)> {
    let mut names: Vec<String> = std::fs::read_dir(folder)
        .map(|rd| {
            rd.filter_map(|e| e.ok())
                .map(|e| e.file_name().to_string_lossy().into_owned())
                .collect()
        })
        .unwrap_or_default();
    names.sort();
    let mut found: Vec<(String, String)> = Vec::new();
    for name in names {
        let (stem, ext) = py::splitext(&name);
        let ext = ext.to_lowercase();
        let path = py::join(folder, &name);
        if ext == ".png" && std::fs::metadata(&path).is_ok_and(|m| m.is_file()) {
            if !found.iter().any(|(s, _)| s == stem) {
                found.push((stem.to_string(), path));
            }
        } else if matches!(ext.as_str(), ".jpg" | ".jpeg" | ".webp") {
            let _ = writeln!(so, "SKIP {path}: not a PNG (only PNG is read)");
        }
    }
    found
}

fn read_map(path: &str) -> Result<Vec<(String, String)>, String> {
    let bytes = std::fs::read(path).map_err(|e| {
        format!(
            "golden-diff: cannot read --pair-map: {}",
            py::oserror(&e, path)
        )
    })?;
    let text = String::from_utf8(bytes)
        .map_err(|_| "golden-diff: cannot read --pair-map: not UTF-8 text".to_string())?;
    let text = text.replace("\r\n", "\n").replace('\r', "\n");
    let mut mapping: Vec<(String, String)> = Vec::new();
    for line in text.split_inclusive('\n') {
        let parts: Vec<&str> = line
            .split('#')
            .next()
            .unwrap_or("")
            .split_whitespace()
            .collect();
        match parts.len() {
            0 => {}
            2 => match mapping.iter_mut().find(|(k, _)| k == parts[0]) {
                Some(slot) => slot.1 = parts[1].to_string(),
                None => mapping.push((parts[0].to_string(), parts[1].to_string())),
            },
            _ => {
                return Err(format!(
                    "golden-diff: bad --pair-map line: {}",
                    line.trim_end()
                ))
            }
        }
    }
    Ok(mapping)
}

fn pair_mode(args: &Args) -> i32 {
    let reference_dir = args.pair.as_deref().unwrap_or_default();
    let out_dir = args.out.as_deref().unwrap_or_default();
    let is_dir = |p: &str| std::fs::metadata(p).is_ok_and(|m| m.is_dir());
    let build_dir = match args.paths.as_slice() {
        [one] if is_dir(one) && is_dir(reference_dir) => one.as_str(),
        _ => {
            eprintln!("golden-diff: --pair needs an existing <reference_dir> and exactly one existing <build_dir>");
            return 64;
        }
    };
    let stdout = std::io::stdout();
    let mut so = stdout.lock();
    let builds = listing(build_dir, &mut so);
    let refs = listing(reference_dir, &mut so);
    if builds.is_empty() || refs.is_empty() {
        let _ = so.flush();
        eprintln!(
            "golden-diff: no images in {}",
            if builds.is_empty() {
                build_dir
            } else {
                reference_dir
            }
        );
        return 64;
    }
    let mapping = match &args.pair_map {
        Some(p) if !p.is_empty() => match read_map(p) {
            Ok(m) => m,
            Err(e) => {
                let _ = so.flush();
                eprintln!("{e}");
                return 64;
            }
        },
        _ => Vec::new(),
    };
    let mapped = |stem: &str| -> String {
        mapping
            .iter()
            .find(|(k, _)| k == stem)
            .map_or_else(|| stem.to_string(), |(_, v)| v.clone())
    };
    let ref_of = |stem: &str| refs.iter().find(|(s, _)| s == stem).map(|(_, p)| p.clone());
    let mut pairs: Vec<(String, String, String)> = Vec::new();
    let mut used: Vec<String> = Vec::new();
    for (stem, path) in &builds {
        let ref_stem = mapped(stem);
        if let Some(rpath) = ref_of(&ref_stem) {
            pairs.push((stem.clone(), path.clone(), rpath));
            if !used.contains(&ref_stem) {
                used.push(ref_stem);
            }
        }
    }
    if !make_out(out_dir) {
        return 1;
    }
    let load = |p: &str| {
        std::fs::read(p)
            .map_err(|e| py::oserror(&e, p))
            .and_then(|d| read_png(&d))
    };
    let mut groups: BTreeMap<String, Vec<(Image, Image)>> = BTreeMap::new();
    for (stem, bpath, rpath) in &pairs {
        let (reference, build) = match load(rpath).and_then(|r| load(bpath).map(|b| (r, b))) {
            Ok(both) => both,
            Err(e) => {
                let _ = writeln!(so, "SKIP {bpath} / {rpath}: {e}");
                continue;
            }
        };
        let score = pair_score(&reference, &build);
        let aspect = (reference.w as f64 / reference.h as f64 - build.w as f64 / build.h as f64)
            .abs()
            > 0.02;
        let _ = writeln!(
            so,
            "{score:6.2}  ref {rpath} {}x{}  build {bpath} {}x{}{}",
            reference.w,
            reference.h,
            build.w,
            build.h,
            if aspect { "  ASPECT" } else { "" }
        );
        groups
            .entry(group_of(stem))
            .or_default()
            .push((reference, build));
    }
    let gap = 6;
    for (group, items) in &groups {
        let sizes: Vec<(usize, [usize; 2])> = items
            .iter()
            .map(|(r, b)| pair_size((r.w, r.h), (b.w, b.h)))
            .collect();
        let width = sizes.iter().map(|(_, w)| w[0] + w[1]).max().unwrap_or(0) + 3 * gap;
        let sheet = py::join(out_dir, &format!("{}-pair.png", sheet_name(group)));
        let mut rows: Vec<Vec<Rgb>> = vec![vec![WHITE; width]; gap];
        for ((reference, build), (h, [rw, bw])) in items.iter().zip(&sizes) {
            let (left, right) = (scaled(reference, *rw, *h), scaled(build, *bw, *h));
            for y in 0..*h {
                let mut line = vec![WHITE; gap];
                line.extend_from_slice(&left[y]);
                line.extend_from_slice(&[WHITE; 6]);
                line.extend_from_slice(&right[y]);
                line.resize(width, WHITE);
                rows.push(line);
            }
            rows.extend(std::iter::repeat_n(vec![WHITE; width], gap));
        }
        if let Err(e) = write_png(&sheet, width, &rows) {
            eprintln!("golden-diff: cannot write {}", py::oserror(&e, &sheet));
            return 1;
        }
        let _ = writeln!(
            so,
            "sheet {sheet} ({} pairs, reference left, build right)",
            items.len()
        );
    }
    for (stem, path) in &builds {
        if ref_of(&mapped(stem)).is_none() {
            let _ = writeln!(so, "unmatched build {path}");
        }
    }
    for (stem, path) in &refs {
        if !used.contains(stem) {
            let _ = writeln!(so, "unmatched reference {path}");
        }
    }
    let _ = writeln!(
        so,
        "summary: {} pairs, {} sheets, {} unmatched build, {} unmatched reference (built-in PNG reader)",
        pairs.len(),
        groups.len(),
        builds.len() - pairs.len(),
        refs.len() - used.len()
    );
    0
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn groups_strip_size_theme_and_scale_suffixes() {
        assert_eq!(group_of("goldens/home_dark_390x844.png"), "goldens/home");
        assert_eq!(group_of("goldens/home.Light-2x.png"), "goldens/home");
        assert_eq!(group_of("card_tablet"), "card");
        assert_eq!(sheet_name("/a b/c"), "a_b_c");
    }

    #[test]
    fn written_png_reads_back() {
        let dir = std::env::temp_dir().join(format!("golden-rt-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("x.png");
        let rows = vec![vec![[1, 2, 3], [4, 5, 6]], vec![[7, 8, 9], [10, 11, 12]]];
        write_png(path.to_str().unwrap(), 2, &rows).unwrap();
        let img = read_png(&std::fs::read(&path).unwrap()).unwrap();
        assert_eq!((img.w, img.h), (2, 2));
        assert_eq!(img.at(1, 1), [10, 11, 12, 255]);
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn rounding_and_pair_sizes() {
        assert_eq!(pair_size((100, 200), (300, 200)), (200, [100, 300]));
        assert_eq!(pair_size((2000, 100), (10, 100)).0, 45);
    }
}
