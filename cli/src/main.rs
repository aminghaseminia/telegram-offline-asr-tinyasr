//! tinyasr-cli — transcribe a WAV file with Telegram's on-device ASR engine (tinyasr).
//!
//! Pure Rust, no dependencies beyond the vendored tinyasr crate. Input audio is converted
//! to mono 16 kHz f32 in-process (16/24/32-bit PCM, 32/64-bit float, any channel count and
//! sample rate; linear resampling). Output is plain text, JSON (word timestamps), or SRT.

use std::env;
use std::fs;
use std::io::Write;
use std::process;
use std::time::Instant;

use tinyasr::{Files, Models, Transcription, Word};

const OUT_RATE: u32 = 16_000;
const DEFAULT_MODEL: &str = "models/en-ru-uk.tzf";
const DEFAULT_VAD: &str = "models/silero_vad.onnx";

struct Args {
    audio: Option<String>,
    model: String,
    vad: String,
    langs: Vec<String>,
    beam: usize,
    threads: usize,
    format: Format,
    list_langs: bool,
}

#[derive(Clone, Copy, PartialEq)]
enum Format {
    Text,
    Json,
    Srt,
}

fn usage() -> String {
    format!(
        "\
tinyasr-cli — Telegram Offline ASR (tinyasr) command-line transcriber

USAGE:
    tinyasr-cli [OPTIONS] <audio.wav>

OPTIONS:
    -m, --model <path>    Recognizer model (.tzf)  [default: {DEFAULT_MODEL}]
    -v, --vad <path>      Silero VAD ONNX file     [default: {DEFAULT_VAD}]
    -l, --lang <codes>    Comma-separated languages, e.g. en or en,ru,uk
                          [default: every language in the model]
    -b, --beam <n>        Beam width of the full-context pass  [default: 4]
    -t, --threads <n>     Inference threads, 1..=16  [default: min(4, CPU cores)]
        --json            Word-level JSON output
        --srt             SubRip subtitles (one cue per decoded piece)
        --list-langs      Print the languages of the model and exit
        --version         Print the tinyasr ABI/model-format version and exit
    -h, --help            Print this help

ENVIRONMENT:
    TINYASR_MODEL, TINYASR_VAD   Defaults for --model / --vad

EXAMPLES:
    tinyasr-cli speech.wav
    tinyasr-cli -l en -b 4 --json speech.wav
    tinyasr-cli --srt -m models/en-fa.tzf -l fa speech.wav > out.srt

Input must be WAV. Convert anything else first:
    ffmpeg -i input.mp3 -ar 16000 -ac 1 -c:a pcm_s16le speech.wav
"
    )
}

fn parse_args() -> Result<Args, String> {
    let mut a = Args {
        audio: None,
        model: env::var("TINYASR_MODEL").unwrap_or_else(|_| DEFAULT_MODEL.to_string()),
        vad: env::var("TINYASR_VAD").unwrap_or_else(|_| DEFAULT_VAD.to_string()),
        langs: Vec::new(),
        beam: 4,
        threads: std::thread::available_parallelism().map(|n| n.get()).unwrap_or(1).min(4),
        format: Format::Text,
        list_langs: false,
    };

    let mut it = env::args().skip(1);
    while let Some(arg) = it.next() {
        match arg.as_str() {
            "-h" | "--help" => {
                print!("{}", usage());
                process::exit(0);
            }
            "--version" => {
                println!("tinyasr version {} (TZF7 model format)", tinyasr::version());
                process::exit(0);
            }
            "--list-langs" => a.list_langs = true,
            "--json" => a.format = Format::Json,
            "--srt" => a.format = Format::Srt,
            "-m" | "--model" => a.model = next(&mut it, arg.as_str())?,
            "-v" | "--vad" => a.vad = next(&mut it, arg.as_str())?,
            "-l" | "--lang" => {
                let v = next(&mut it, arg.as_str())?;
                a.langs.extend(v.split(',').map(|s| s.trim().to_string()).filter(|s| !s.is_empty()));
            }
            "-b" | "--beam" => {
                a.beam = next(&mut it, arg.as_str())?.parse().map_err(|_| "invalid --beam".to_string())?;
                if a.beam == 0 {
                    return Err("--beam must be >= 1".into());
                }
            }
            "-t" | "--threads" => {
                a.threads = next(&mut it, arg.as_str())?.parse().map_err(|_| "invalid --threads".to_string())?;
                if a.threads == 0 || a.threads > 16 {
                    return Err("--threads must be 1..=16".into());
                }
            }
            s if s.starts_with('-') => return Err(format!("unknown option: {s}")),
            s => {
                if a.audio.is_some() {
                    return Err("only one audio file at a time".into());
                }
                a.audio = Some(s.to_string());
            }
        }
    }
    Ok(a)
}

fn next(it: &mut impl Iterator<Item = String>, opt: &str) -> Result<String, String> {
    it.next().ok_or_else(|| format!("missing value for {opt}"))
}

fn main() {
    if let Err(e) = run() {
        eprintln!("tinyasr-cli: {e}");
        process::exit(1);
    }
}

fn run() -> Result<(), String> {
    let args = parse_args()?;

    let asr = fs::read(&args.model).map_err(|e| format!("cannot read model {}: {e}", args.model))?;
    let vad = fs::read(&args.vad).map_err(|e| format!("cannot read VAD {}: {e}", args.vad))?;

    let mut models = Models::load(Files { asr: &asr, vad: &vad })
        .map_err(|e| format!("tinyasr_load failed: {e}"))?;
    models.set_threads(args.threads);

    let model_langs: Vec<String> = models.langs().iter().map(|s| s.to_string()).collect();
    if args.list_langs {
        println!("{}", model_langs.join(", "));
        return Ok(());
    }

    let audio_path = args.audio.as_ref().ok_or_else(|| "no audio file given (try --help)".to_string())?;

    // Validate requested languages against the model before doing any work.
    for l in &args.langs {
        if !model_langs.iter().any(|m| m.eq_ignore_ascii_case(l)) {
            return Err(format!(
                "language '{l}' is not in this model; it has: {}",
                model_langs.join(", ")
            ));
        }
    }

    let (pcm, src_rate) = read_wav(audio_path)?;
    let pcm = if src_rate == OUT_RATE { pcm } else { resample(&pcm, src_rate, OUT_RATE) };
    let duration = pcm.len() as f64 / OUT_RATE as f64;

    let lang_refs: Vec<&str> = args.langs.iter().map(|s| s.as_str()).collect();
    let started = Instant::now();

    let mut transcription = Transcription::new(&models, &pcm, &lang_refs, args.beam);
    let lang = transcription.lang().to_string();
    let mut pieces: Vec<Vec<Word>> = Vec::new();
    for piece in transcription.by_ref() {
        if !piece.is_empty() {
            pieces.push(piece);
        }
    }
    let elapsed = started.elapsed().as_secs_f64();

    let mut out = std::io::stdout().lock();
    match args.format {
        Format::Text => {
            for piece in &pieces {
                writeln!(out, "{}", join_words(piece)).map_err(|e| e.to_string())?;
            }
        }
        Format::Json => {
            let words: Vec<&Word> = pieces.iter().flatten().collect();
            let mut s = String::from("{\"language\":");
            json_string(&mut s, &lang);
            s.push_str(",\"duration\":");
            s.push_str(&format!("{duration:.3}"));
            s.push_str(",\"text\":");
            let all: Vec<Word> = pieces.iter().flatten().cloned().collect();
            json_string(&mut s, &join_words(&all));
            s.push_str(",\"words\":[");
            for (i, w) in words.iter().enumerate() {
                if i > 0 {
                    s.push(',');
                }
                s.push_str("{\"text\":");
                json_string(&mut s, &w.text);
                s.push_str(&format!(",\"start\":{:.3},\"end\":{:.3},\"join\":{}}}", w.start, w.end, w.join));
            }
            s.push_str("]}");
            writeln!(out, "{s}").map_err(|e| e.to_string())?;
        }
        Format::Srt => {
            for (i, piece) in pieces.iter().enumerate() {
                let start = piece.first().map(|w| w.start).unwrap_or(0.0);
                let end = piece.last().map(|w| w.end).unwrap_or(start);
                writeln!(out, "{}\n{} --> {}\n{}\n", i + 1, srt_time(start), srt_time(end), join_words(piece))
                    .map_err(|e| e.to_string())?;
            }
        }
    }

    eprintln!(
        "tinyasr: {:.2}s audio in {:.2}s ({:.2}x realtime), language {}, {} thread(s), beam {}",
        duration,
        elapsed,
        duration / elapsed.max(1e-9),
        lang,
        args.threads,
        args.beam
    );
    Ok(())
}

fn join_words(words: &[Word]) -> String {
    let mut s = String::new();
    for w in words {
        if !s.is_empty() && !w.join {
            s.push(' ');
        }
        s.push_str(&w.text);
    }
    s
}

fn json_string(out: &mut String, s: &str) {
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
}

fn srt_time(t: f32) -> String {
    let ms = (t.max(0.0) * 1000.0).round() as u64;
    let (h, m, s, ms) = (ms / 3_600_000, (ms / 60_000) % 60, (ms / 1000) % 60, ms % 1000);
    format!("{h:02}:{m:02}:{s:02},{ms:03}")
}

/// Minimal RIFF/WAVE reader: PCM 8/16/24/32-bit and IEEE float 32/64-bit, any channel count.
fn read_wav(path: &str) -> Result<(Vec<f32>, u32), String> {
    let b = fs::read(path).map_err(|e| format!("cannot read {path}: {e}"))?;
    if b.len() < 44 || &b[0..4] != b"RIFF" || &b[8..12] != b"WAVE" {
        return Err(format!("{path} is not a RIFF/WAVE file"));
    }

    let mut pos = 12usize;
    let mut fmt: Option<(u16, u16, u32, u16)> = None; // (format, channels, rate, bits)
    let mut data: Option<(usize, usize)> = None;

    while pos + 8 <= b.len() {
        let id = &b[pos..pos + 4];
        let size = u32::from_le_bytes([b[pos + 4], b[pos + 5], b[pos + 6], b[pos + 7]]) as usize;
        let body = pos + 8;
        if body + size > b.len() {
            // truncated chunk: clamp (some encoders write a bogus size on the last chunk)
            if id == b"data" {
                data = Some((body, b.len()));
                break;
            }
            return Err(format!("{path}: truncated WAV chunk"));
        }
        match id {
            b"fmt " => {
                if size < 16 {
                    return Err(format!("{path}: short fmt chunk"));
                }
                let mut format = u16::from_le_bytes([b[body], b[body + 1]]);
                let channels = u16::from_le_bytes([b[body + 2], b[body + 3]]);
                let rate = u32::from_le_bytes([b[body + 4], b[body + 5], b[body + 6], b[body + 7]]);
                let bits = u16::from_le_bytes([b[body + 14], b[body + 15]]);
                // WAVE_FORMAT_EXTENSIBLE: the real format is the first two bytes of the subformat GUID.
                if format == 0xFFFE && size >= 40 {
                    format = u16::from_le_bytes([b[body + 24], b[body + 25]]);
                }
                fmt = Some((format, channels, rate, bits));
            }
            b"data" => data = Some((body, body + size)),
            _ => {}
        }
        pos = body + size + (size & 1);
    }

    let (format, channels, rate, bits) = fmt.ok_or_else(|| format!("{path}: no fmt chunk"))?;
    let (start, end) = data.ok_or_else(|| format!("{path}: no data chunk"))?;
    if channels == 0 || rate == 0 {
        return Err(format!("{path}: invalid WAV header"));
    }

    let bytes = &b[start..end];
    let frame = channels as usize * (bits as usize / 8);
    if frame == 0 {
        return Err(format!("{path}: invalid WAV sample size"));
    }
    let frames = bytes.len() / frame;
    let mut out = Vec::with_capacity(frames);

    for i in 0..frames {
        let mut sum = 0.0f32;
        for c in 0..channels as usize {
            let o = i * frame + c * (bits as usize / 8);
            let v = match (format, bits) {
                (1, 8) => (bytes[o] as f32 - 128.0) / 128.0,
                (1, 16) => i16::from_le_bytes([bytes[o], bytes[o + 1]]) as f32 / 32768.0,
                (1, 24) => {
                    let x = i32::from_le_bytes([bytes[o], bytes[o + 1], bytes[o + 2], 0]) << 8 >> 8;
                    x as f32 / 8_388_608.0
                }
                (1, 32) => i32::from_le_bytes([bytes[o], bytes[o + 1], bytes[o + 2], bytes[o + 3]]) as f32 / 2_147_483_648.0,
                (3, 32) => f32::from_le_bytes([bytes[o], bytes[o + 1], bytes[o + 2], bytes[o + 3]]),
                (3, 64) => {
                    let v = f64::from_le_bytes([
                        bytes[o], bytes[o + 1], bytes[o + 2], bytes[o + 3],
                        bytes[o + 4], bytes[o + 5], bytes[o + 6], bytes[o + 7],
                    ]);
                    v as f32
                }
                _ => return Err(format!("{path}: unsupported WAV encoding (format {format}, {bits} bits)")),
            };
            sum += v;
        }
        out.push(sum / channels as f32);
    }
    Ok((out, rate))
}

fn resample(x: &[f32], from: u32, to: u32) -> Vec<f32> {
    if from == to || x.is_empty() {
        return x.to_vec();
    }
    let ratio = to as f64 / from as f64;
    let n = (x.len() as f64 * ratio).round() as usize;
    let mut out = Vec::with_capacity(n);
    for i in 0..n {
        let t = i as f64 / ratio;
        let a = t.floor() as usize;
        let f = (t - a as f64) as f32;
        let s = x.get(a).copied().unwrap_or(0.0);
        let e = x.get(a + 1).copied().unwrap_or(s);
        out.push(s + (e - s) * f);
    }
    out
}
