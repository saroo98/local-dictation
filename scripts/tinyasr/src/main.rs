// SPDX-License-Identifier: GPL-3.0-or-later
use flate2::read::GzDecoder;
use std::io::{self, Read, Write};
use tinyasr::{DEFAULT_BEAM, Files, Models, Transcription};

fn unpack(path: &std::path::Path) -> io::Result<Vec<u8>> {
    if path.extension().is_some_and(|ext| ext == "tzf") {
        if std::fs::metadata(path)?.len() > 256 << 20 {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "oversized model",
            ));
        }
        return std::fs::read(path);
    }
    let mut data = Vec::new();
    GzDecoder::new(std::fs::File::open(path)?)
        .take(64 << 20)
        .read_to_end(&mut data)?;
    Ok(data)
}

// TinyASR excludes pieces containing another dialect's letters before beam search.
// The pinned Kurdish TZF7 pack stores Kurmanji first and Sorani second.
fn restrict_sorani(asr: &mut Vec<u8>) -> Result<(), &'static str> {
    const OWNER: &[u8] = b"ku-Sorani\x0a\x00lang.0.own\x14\x00";
    const LATIN: &[u8; 52] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
    let end = asr.len().min(2048);
    let pos = asr[..end]
        .windows(OWNER.len())
        .position(|s| s == OWNER)
        .ok_or("unexpected Kurdish language settings")?
        + OWNER.len();
    // Token zero must stay eligible. Its internal label <blk> also contains Latin letters.
    let start = asr.len().saturating_sub(65536);
    let index = asr[start..]
        .windows(7)
        .position(|s| s == b"\x05\x00<blk>")
        .ok_or("missing Kurdish blank token")?
        + start;
    // Penalize blank emissions on the pinned Sorani decoder so it keeps short phrases.
    const BIAS: &[u8] = b"\x19\x00joiner.output_linear.bias\x00\x01\x20\x08\0\0\0\0\0";
    const BLANK_BIAS: f32 = 2.5989547;
    const BLANK_PENALTY: f32 = 4.0;
    let tail = &mut asr[index.saturating_sub(5 << 20)..index];
    let offset = tail
        .windows(BIAS.len())
        .position(|s| s == BIAS)
        .ok_or("missing Kurdish joiner bias")?
        + BIAS.len();
    let blank = tail
        .get_mut(offset..offset + 4)
        .ok_or("missing blank bias")?;
    if blank != BLANK_BIAS.to_le_bytes() {
        return Err("unexpected Kurdish blank bias");
    }
    blank.copy_from_slice(&(BLANK_BIAS - BLANK_PENALTY).to_le_bytes());
    asr[index + 3..index + 6].copy_from_slice(b"000");
    asr[pos - 2] += LATIN.len() as u8;
    // Four-byte alignment of all following tensors must be preserved.
    asr.reserve_exact(LATIN.len());
    asr.splice(pos..pos, LATIN.iter().copied());
    Ok(())
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = std::env::args_os().skip(1).map(std::path::PathBuf::from);
    let path = args.next().ok_or("missing model")?;
    let vad = args.next().ok_or("missing VAD")?;
    let load = |strict| -> Result<Models, Box<dyn std::error::Error>> {
        let mut asr = unpack(&path)?;
        if strict {
            restrict_sorani(&mut asr)?;
        }
        let mut models = Models::load(Files {
            asr: &asr,
            vad: &unpack(&vad)?,
        })?;
        models.set_threads(std::thread::available_parallelism().map_or(1, |n| n.get().min(4)));
        Ok(models)
    };
    let mut strict = args
        .next()
        .is_some_and(|dialect| dialect.as_os_str() == "ckb");
    let mut models = load(strict)?;
    let mut input = io::stdin().lock();
    let mut output = io::stdout().lock();
    output.write_all(b"OKAY")?;
    output.flush()?;
    let mut header = [0; 12];
    while input.read_exact(&mut header).is_ok() {
        let len = u32::from_le_bytes(header[..4].try_into()?) as usize;
        if len > 16000 * 60 * 60 * 4 {
            return Err("recording too long".into());
        }
        let lang = std::str::from_utf8(&header[4..])?.trim_end_matches('\0');
        // The shared audio pipe reserves eight bytes for the language code.
        let lang = match lang {
            "ckb" => "ku-Sorani",
            "kmr" => "ku-Kurmanji",
            code => code,
        };
        if lang != "auto" && !models.langs().contains(&lang) {
            return Err("language not in pack".into());
        }
        let sorani = lang == "ku-Sorani";
        if strict != sorani {
            drop(models);
            strict = sorani;
            models = load(strict)?;
        }
        let mut samples = Vec::new();
        let mut chunk = [0; 16384];
        while samples.len() < len {
            let bytes = &mut chunk[..(len - samples.len()).min(4096) * 4];
            input.read_exact(bytes)?;
            samples.extend(
                bytes
                    .chunks_exact(4)
                    .map(|b| f32::from_le_bytes(b.try_into().unwrap())),
            );
        }
        let mut text = String::new();
        for word in Transcription::new(&models, &samples, &[lang], DEFAULT_BEAM).flatten() {
            if !word.join && !text.is_empty() {
                text.push(' ');
            }
            text.push_str(&word.text);
        }
        output.write_all(&u32::try_from(text.len())?.to_le_bytes())?;
        output.write_all(text.as_bytes())?;
        output.flush()?;
    }
    Ok(())
}

#[test]
fn sorani_reserves_latin_letters_and_penalizes_only_the_blank() {
    let mut data = b"ku-Sorani\x0a\x00lang.0.own\x14\x00".to_vec();
    data.extend_from_slice("çêîşûÇÊÎŞÛ".as_bytes());
    assert!(restrict_sorani(&mut data).is_err());
    data.extend_from_slice(b"\x19\x00joiner.output_linear.bias\x00\x01\x20\x08\0\0\0\0\0");
    let bias = data.len();
    data.extend_from_slice(&0_f32.to_le_bytes());
    data.extend_from_slice(b"next\x05\x00<blk>");
    assert!(restrict_sorani(&mut data).is_err());
    data[bias..bias + 4].copy_from_slice(&2.5989547_f32.to_le_bytes());
    let size = data.len();
    restrict_sorani(&mut data).unwrap();
    assert_eq!(data.len(), size + 52);
    assert!(data.ends_with(b"next\x05\x00<000>"));
    assert_eq!(&data[bias + 52..bias + 56], &(-1.4010453_f32).to_le_bytes());
    assert!(data.windows(7).any(|w| w == b"\x48\x00ABCDE"));
}
