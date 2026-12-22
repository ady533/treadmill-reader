#!/usr/bin/env python3
"""A second narrator for the treadmill reader: reads some pages of a book in an Irish voice.

Run by hand for the stretch you want; it is not part of the background maker (tts.py), and the usual
voice's audio is never touched. Everything but the voice is tts.py's own: the words spoken, the pacing by
bits per second, the MP3s, the word timings.

  irish.py --book ID [--from PAGE] [--minutes 90] [--ver m|o]
     PAGE: default the bookmark.  --ver m: the modern-English pages where there are some (default: the
     version the book is listened to in).  Pages already made are skipped, so running it again carries on.

Files (beside the usual ones; serve.py finds them there, the Listen page's voice button switches):
  <root>/.treadmill/audio/<book>/ie/     the book itself        pNNN.mp3, pNNN.words.json, manifest.json
  <root>/.treadmill/audio/<book>/m/ie/   its modern English     (the same formats as tts.py's)
To drop the Irish voice of a book, delete those folders.

The voice: "Jenny (Dioco)", an Irish narrator who recorded a 30-hour set for this purpose
(github.com/dioco-group/jenny-tts-dataset: call her Jenny); the Piper model en_GB-jenny_dioco-medium, run
with onnxruntime, about 20x faster than real time here. Files in ~/data/treadmill/models/irish.
Run with ~/data/treadmill/venv/bin/python (the maker's own venv; nothing extra to install).
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tts  # noqa: E402

MODEL = os.path.expanduser("~/data/treadmill/models/irish/en_GB-jenny_dioco-medium.onnx")
LEVEL = 10 ** (-21.8 / 20)                                 # the usual voice's loudness (Franklin p59-75: -21.1 to -23.1 dB)
tts.ENGINE = "piper/jenny_dioco-medium/%s/L1" % tts.PACE      # part of each page's hash
tts.OLD_ENGINES = []
tts.SR = 22050                                             # this model's rate (the MP3s keep it)
tts.SPP = 0.0781                                           # seconds per sound at speed 1 (--calibrate, modern Franklin p59-63)


class Piper:
    """The Piper model behind the one call tts.Voice makes: create(text, voice, speed, lang)."""
    def __init__(self, threads):
        import numpy as np
        import onnxruntime as ort
        import phonemizer
        from kokoro_onnx.tokenizer import Tokenizer       # sets espeak up, and counts sounds for the pacing
        self.np, self.phonemizer, self.tokenizer = np, phonemizer, Tokenizer()
        with open(MODEL + ".json", encoding="utf-8") as f:
            cfg = json.load(f)
        if cfg["audio"]["sample_rate"] != tts.SR:
            raise RuntimeError("unexpected sample rate")
        # only the sounds it was trained on; a diphthong ("aɪ") is one symbol of its own, so longest first
        self.ids = {k: v[0] for k, v in cfg["phoneme_id_map"].items() if k in cfg["phoneme_counts"] or k in "_^$"}
        self.sounds = re.compile("|".join(sorted((re.escape(k) for k in self.ids if k not in "_^$"), key=len, reverse=True)))
        self.lang, inf = cfg["espeak"]["voice"], cfg["inference"]
        self.noise, self.length, self.noise_w = inf["noise_scale"], inf["length_scale"], inf["noise_w"]
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        self.s = ort.InferenceSession(MODEL, so, providers=["CPUExecutionProvider"])

    def create(self, text, voice=None, speed=1.0, lang=None):
        np = self.np
        text = re.sub(r"[“”\"\[\]]", "", text).replace("’", "'").replace("‘", "'")
        text = re.sub(r"\s*(?:—|–|--|:(?=\s|$)|[()])\s*", ", ", text).replace("…", "...")     # marks it never saw: a pause
        text = re.sub(r"(?:,\s*)+([,.;!?])", r"\1", text).strip(", ") if re.search(r"\w", text) else text
        ph = self.phonemizer.phonemize(text, self.lang, preserve_punctuation=True, with_stress=True).strip()
        seq = [self.ids["^"], self.ids["_"]]
        for c in self.sounds.findall(ph):
            seq += [self.ids[c], self.ids["_"]]
        seq.append(self.ids["$"])
        feed = {"input": np.array([seq], dtype=np.int64), "input_lengths": np.array([len(seq)], dtype=np.int64),
                "scales": np.array([self.noise, self.length / speed, self.noise_w], dtype=np.float32)}
        return self.s.run(None, feed)[0].squeeze(), tts.SR


class Narrator(tts.Voice):
    """tts.Voice with the Irish voice in it, as loud as the usual one (a switch should not make you jump)."""
    def __init__(self, threads):
        self.k = Piper(threads)
        self.np = self.k.np

    def say(self, blocks, speeds=None, lens=None):
        np = self.np
        a = super().say(blocks, speeds, lens)
        n = tts.SR // 20                                   # loudness of the spoken parts, in 50 ms steps
        e = np.sqrt((a[: len(a) // n * n].reshape(-1, n) ** 2).mean(axis=1))
        if len(e) and e.max() > 0:
            e = e[e > e.max() * 0.05]
            a = a * min(0.89 / float(np.abs(a).max()), LEVEL / float(np.sqrt((e ** 2).mean())))
        return a


def main():
    ap = argparse.ArgumentParser(description="Read part of a book in an Irish voice.")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent))
    ap.add_argument("--book", required=True)
    ap.add_argument("--from", dest="start", type=int, help="first page (default: the bookmark)")
    ap.add_argument("--minutes", type=float, default=90, help="how much listening to make (default 90)")
    ap.add_argument("--ver", choices=("m", "o"))
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--calibrate", action="store_true", help="measure this voice's seconds per sound and stop")
    a = ap.parse_args()
    lib = tts.Library(a.root)
    if a.book not in lib.books():
        sys.exit("no such book: " + a.book)
    pages = tts.book_pages(lib.site, a.book)
    if not a.start:
        m = tts.MARK_RE.fullmatch(str((tts.read_json(lib.state_file, {}).get("p") or {}).get(a.book, "")))
        a.start = int(m.group(1)) if m else 1
    if not a.ver:
        pref = tts.read_json(lib.root / ".treadmill" / "listen.json", {}).get(a.book) or {}
        a.ver = "m" if pref.get("ver") == "m" else "o"
    modern = lib.modern_pages(a.book, pages) if a.ver == "m" else {}
    voice = Narrator(a.threads)

    def source(n):
        return (modern[n], True) if n in modern else (lib.site / a.book / pages[n], False)

    if a.calibrate:
        secs = snd = 0.0
        for n in [k for k in sorted(pages) if k >= a.start][:5]:
            blocks = tts.page_speech(tts.read_page(*source(n)))
            lens = []
            voice.say(blocks, speeds=[1.0] * len(tts.plan(blocks)), lens=lens)
            secs += sum(lens)
            snd += sum(voice.phonemes(p) for _, p in tts.plan(blocks))
        print("seconds per sound at speed 1: %.4f" % (secs / snd))
        return
    lm, ears, total, t0 = tts.Bits(a.threads), tts.Ears(a.threads), 0.0, time.time()
    for n in [k for k in sorted(pages) if k >= a.start]:
        if total >= a.minutes * 60:
            break
        src, wrap = source(n)
        fname = pages[n]
        adir = lib.audio / a.book / ("m" if wrap else "") / "ie"
        h, _ = lib.speech(str(src), wrap)
        e = (tts.read_json(adir / "manifest.json", {}).get("pages") or {}).get(str(n)) or {}
        # a page read before years were said as years is kept unless tts.YEARS_REREAD names the book
        ok = lib.kept(a.book, str(src), wrap, e.get("h"), adir / tts.mp3_name(fname)) or h
        timed = tts.read_json(adir / (fname[:-5] + ".words.json"), {}).get("h") == ok
        if e.get("h") == ok and (e.get("d") == 0 or (timed and (adir / tts.mp3_name(fname)).is_file())):
            total += e["d"]
            continue
        r = tts.make_page(lib, voice, a.book, n, fname, h, src, adir, wrap, lm)
        if not r:
            sys.exit("page %d changed while it was read; run this again" % n)
        secs, took, audio = r
        total += secs
        share = tts.time_page(ears, voice.np, src, wrap, adir, fname, h, tts.to16k(voice.np, audio)) if secs else 1
        print("p%d: %.0f s of audio in %.0f s, %d%% of words matched  (%.0f min so far)"
              % (n, secs, took, round(100 * share), total / 60), flush=True)
    print("done: %.0f min of audio from page %d, in %.0f s" % (total / 60, a.start, time.time() - t0))


if __name__ == "__main__":
    main()
