#!/usr/bin/env python3
"""Circuit-bend images in software. Needs numpy, ImageMagick and ffmpeg.

    ./bend.py photo.jpg echo                    one effect
    ./bend.py photo.jpg desync echo stuck-bit   chain, applied left to right
    ./bend.py photo.jpg --sheet                 every effect on one contact sheet
    ./bend.py photo.jpg echo --animate rate     looping GIF (also -o x.webp, -o x.mp4)
"""
import argparse
import copy
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np


def run(cmd, data=None):
    p = subprocess.run(cmd, input=data, capture_output=True)
    if p.returncode:
        sys.exit(f"{cmd[0]} failed:\n{p.stderr.decode(errors='replace')}")
    return p.stdout


def load(path, max_side):
    """Decode to an (height, width, 3) uint8 array."""
    # "[0]" takes the first frame of animations; ">" only ever shrinks.
    ppm = run(["magick", f"{path}[0]", "-auto-orient", "-resize", f"{max_side}x{max_side}>",
               "-background", "black", "-flatten", "-colorspace", "sRGB",
               "-type", "TrueColor", "-depth", "8", "ppm:-"])
    _, size, _, body = ppm.split(b"\n", 3)
    w, h = map(int, size.split())
    return np.frombuffer(body, np.uint8).reshape(h, w, 3).copy()


def save(img, path):
    h, w, _ = img.shape
    run(["magick", "-size", f"{w}x{h}", "-depth", "8", "rgb:-", str(path)], img.tobytes())


# --- 1. Sonification: treat pixel bytes as audio ----------------------------

AUDIO = {
    "echo": "aecho=0.8:0.8:90|230:0.6|0.4",
    "flanger": "flanger=delay=20:depth=10:regen=70:speed=0.3",
    "phaser": "aphaser=in_gain=0.8:delay=5:decay=0.7:speed=0.2",
    "chorus": "chorus=0.6:0.9:50|60:0.4|0.32:0.25|0.4:2|1.3",
    "tremolo": "tremolo=f=7:d=0.9",
    "vibrato": "vibrato=f=4:d=0.8",
    "crush": "acrusher=bits=3:samples=12:mix=1",
    "bass": "bass=g=15:f=200",
    "highpass": "highpass=f=1500",
    "reverse": "areverse",
}


def audio(img, effect, o):
    planar = o.layout == "planar"
    a = img.transpose(2, 0, 1) if planar else img
    raw = a.tobytes()
    fmt = ["-f", o.format, "-ar", str(o.rate), "-ac", str(o.channels)]
    out = run(["ffmpeg", "-v", "error", *fmt, "-i", "pipe:0",
               "-af", AUDIO[effect], *fmt, "pipe:1"], raw)
    # Effects may add or drop samples; the image needs exactly the original length.
    out = out[:len(raw)] + raw[len(out):]
    b = np.frombuffer(out, np.uint8).reshape(a.shape)
    return (b.transpose(1, 2, 0) if planar else b).copy()


# --- 2. Digital circuit faults ----------------------------------------------

def stuck_bit(img, rng, k):
    """A data line shorted high on one channel."""
    out = img.copy()
    out[..., rng.integers(3)] |= np.uint8(1 << min(7, 3 + int(2 * k)))
    return out


def cross_wires(img, rng, k):
    """Swap pairs of data lines."""
    order = np.arange(8)
    for _ in range(max(1, round(2 * k))):
        i, j = rng.choice(8, 2, replace=False)
        order[[i, j]] = order[[j, i]]
    return sum(((img >> int(src)) & 1) << dst for dst, src in enumerate(order)).astype(np.uint8)


def address_swap(img, rng, k):
    """Cross two memory address lines, so blocks of pixels trade places."""
    flat = img.reshape(-1, 3)
    addr = np.arange(len(flat))
    top = len(flat).bit_length() - 1
    if top < 2:
        return img
    for _ in range(max(1, round(2 * k))):
        i, j = (int(v) for v in rng.choice(np.arange(min(4, top - 2), top), 2, replace=False))
        differ = ((addr >> i) ^ (addr >> j)) & 1
        swapped = addr ^ ((differ << i) | (differ << j))
        addr = np.where(swapped < len(flat), swapped, addr)
    return flat[addr].reshape(img.shape)


def feedback(img, rng, k):
    """Patch the output back into the input through a delay line."""
    flat = img.astype(np.float32).reshape(-1, 3)
    delay = img.shape[1] * int(rng.integers(2, 12)) + int(rng.integers(5, 60))
    gain = min(0.95, 0.6 * k)
    for start in range(delay, len(flat), delay):
        n = min(delay, len(flat) - start)
        echo = np.roll(flat[start - delay:start - delay + n], 1, axis=1)
        # Wrap instead of clipping: an overflowing adder, not a limiter.
        flat[start:start + n] = (flat[start:start + n] + gain * echo) % 256
    return flat.astype(np.uint8).reshape(img.shape)


def clock_drift(img, rng, k):
    """The read clock runs slightly off, so every line starts in the wrong place."""
    h, w, _ = img.shape
    flat = img.reshape(-1, 3)
    wobble = np.cumsum(rng.normal(0, 0.6 * k, h))
    start = np.arange(h) * w + np.round(wobble + np.arange(h) * 0.7 * k).astype(int)
    return flat[(start[:, None] + np.arange(w)) % len(flat)]


def bit_rot(img, rng, k):
    """Short bursts of random bit flips, like a loose connection."""
    flat = img.copy().reshape(-1)
    for _ in range(int(60 * k)):
        start = rng.integers(len(flat))
        part = flat[start:start + rng.integers(20, 2000)]
        part ^= np.uint8(1 << rng.integers(4, 8))
    return flat.reshape(img.shape)


# --- 3. Analog video faults -------------------------------------------------

def desync(img, rng, k):
    """Colour channels arrive at different times."""
    out = img.copy()
    for c in (0, 2):
        shift = (int(rng.integers(-20, 21) * k), int(rng.integers(-60, 61) * k))
        out[..., c] = np.roll(img[..., c], shift, axis=(0, 1))
    return out


def composite(img, rng, k):
    """Bad sync and chroma on a luma/chroma signal: tearing, smear, hue drift."""
    to_yiq = np.array([[.299, .587, .114], [.596, -.274, -.322], [.211, -.523, .312]])
    yiq = img @ to_yiq.T
    h = len(yiq)
    y = np.arange(h)
    hue = k * 2.5 * np.sin(y / h * 2 * np.pi * rng.uniform(1, 3))
    jitter = rng.normal(0, 1.2 * k, h) + 8 * k * np.sin(y / rng.uniform(4, 12))
    for _ in range(3):  # tear bands
        top = rng.integers(h)
        jitter[top:top + rng.integers(4, h // 8 + 5)] += rng.integers(-50, 51) * k
    chroma = (yiq[..., 1] + 1j * yiq[..., 2]) * np.exp(1j * hue)[:, None]
    chroma = sum(np.roll(chroma, s, axis=1) for s in range(int(14 * k) + 1)) / (int(14 * k) + 1)
    yiq[..., 1], yiq[..., 2] = chroma.real, chroma.imag
    # Ringing: overshoot after sharp luma edges.
    yiq[..., 0] += 0.6 * k * (yiq[..., 0] - np.roll(yiq[..., 0], 4, axis=1))
    for row in y:
        yiq[row] = np.roll(yiq[row], int(jitter[row]), axis=0)
    return np.clip(yiq @ np.linalg.inv(to_yiq).T, 0, 255).astype(np.uint8)


# --- 4. Compressed-data faults ----------------------------------------------

class Undecodable(Exception):
    pass


def jpeg_rot(img, rng, k):
    """Overwrite a few bytes of JPEG scan data; one hit smears everything after it."""
    h, w, _ = img.shape
    with tempfile.TemporaryDirectory() as d:
        src = Path(d, "a.jpg")
        save(img, src)
        data = bytearray(src.read_bytes())
        sos = data.index(b"\xff\xda")
        body = sos + 2 + int.from_bytes(data[sos + 2:sos + 4], "big")
        for pos in rng.integers(body, len(data) - 2, max(1, int(8 * k))):
            # Leave marker bytes alone so the decoder keeps going.
            if 0xFF not in data[pos - 1:pos + 2]:
                data[pos] = rng.integers(0, 255)
        # The decoder complains about the damage; only a missing picture is fatal.
        p = subprocess.run(["magick", "jpeg:-", "-depth", "8", "rgb:-"],
                           input=bytes(data), capture_output=True)
    if len(p.stdout) != img.size:
        raise Undecodable("jpeg-rot: damaged beyond decoding, try another --seed or a lower --amount")
    return np.frombuffer(p.stdout, np.uint8).reshape(h, w, 3).copy()


FAULTS = {f.__name__.replace("_", "-"): f for f in (
    stuck_bit, cross_wires, address_swap, feedback, clock_drift, bit_rot,
    desync, composite, jpeg_rot)}


def bend(img, chain, o):
    for step, name in enumerate(chain):
        # One generator per step: how much one step draws must not disturb the next.
        rng = np.random.default_rng([o.seed, step])
        img = audio(img, name, o) if name in AUDIO else FAULTS[name](img, rng, o.amount)
    return img


# --- Animation --------------------------------------------------------------

KNOBS = {
    "scroll": "the picture moves through the damage",
    "amount": "circuit faults swell and fade",
    "rate": "audio delays stretch and shrink",
    "seed": "different wires get hit in every frame",
}


def frame(img, chain, o, i):
    """Frame i of a loop o.frames long."""
    t = i / o.frames
    f = copy.copy(o)
    if "amount" in o.animate:
        f.amount = o.amount * (0.55 - 0.45 * np.cos(2 * np.pi * t))
    if "rate" in o.animate:
        f.rate = max(1, round(o.rate * (1 + 0.4 * np.sin(2 * np.pi * t))))
    if "seed" in o.animate:
        f.seed = o.seed + i
    shift = round(t * len(img)) if "scroll" in o.animate else 0
    return np.roll(bend(np.roll(img, shift, axis=0), chain, f), -shift, axis=0)


def render(img, chain, o):
    def attempt(i):
        try:
            return frame(img, chain, o, i)
        except Undecodable:
            return None

    with ThreadPoolExecutor() as pool:
        frames = list(pool.map(attempt, range(o.frames)))
    good = [f for f in frames if f is not None]
    if not good:
        sys.exit("jpeg-rot: no frame could be decoded, try another --seed or a lower --amount")
    if len(good) < len(frames):
        print(f"{len(frames) - len(good)} undecodable frame(s) repeat a neighbour", file=sys.stderr)
    # Hold the last good picture over a gap.
    last = good[-1]
    for i, f in enumerate(frames):
        last = frames[i] = last if f is None else f
    if all(np.array_equal(f, frames[0]) for f in frames):
        print("warning: nothing moves; try another --animate knob", file=sys.stderr)
    return frames


ENCODERS = {
    ".gif": ["-vf", "split[a][b];[a]palettegen[p];[b][p]paletteuse", "-loop", "0"],
    ".webp": ["-c:v", "libwebp_anim", "-quality", "80", "-loop", "0"],
    # H.264 in yuv420p needs even dimensions.
    ".mp4": ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-crf", "18",
             "-pix_fmt", "yuv420p", "-movflags", "+faststart"],
}


def save_animation(frames, path, fps):
    h, w, _ = frames[0].shape
    run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{w}x{h}", "-r", str(fps), "-i", "pipe:0",
         *ENCODERS[path.suffix.lower()], str(path)],
        b"".join(f.tobytes() for f in frames))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog=f"audio effects: {' '.join(AUDIO)}\ncircuit faults: {' '.join(FAULTS)}")
    p.add_argument("image", help="input file, or an ImageMagick built-in such as logo:")
    p.add_argument("effects", nargs="*", help="applied in order")
    p.add_argument("--sheet", action="store_true", help="render each effect separately into a contact sheet")
    p.add_argument("-o", "--output", help="output file (default: out/<name>-<effects>-s<seed>.png)")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--amount", type=float, default=1.0, help="strength of circuit faults (default 1)")
    p.add_argument("--max-side", type=int, help="shrink larger inputs (default 1600, animations 480)")
    m = p.add_argument_group("animation")
    m.add_argument("--animate", action="append", choices=KNOBS, metavar="KNOB",
                   help="what changes over time, repeatable: "
                   + "; ".join(f"{k} ({v})" for k, v in KNOBS.items()))
    m.add_argument("--frames", type=int, help="frames per loop (default 24; implies --animate scroll)")
    m.add_argument("--fps", type=int, default=12)
    g = p.add_argument_group("audio effects: how the bytes are read")
    g.add_argument("--rate", type=int, default=44100, help="sample rate; changes delay lengths in pixels")
    g.add_argument("--format", choices=["u8", "mulaw", "alaw", "s16le"], default="u8")
    g.add_argument("--channels", type=int, choices=[1, 3], default=1)
    g.add_argument("--layout", choices=["interleaved", "planar"], default="interleaved")
    o = p.parse_intermixed_args()

    unknown = [e for e in o.effects if e not in AUDIO and e not in FAULTS]
    if unknown:
        p.error(f"unknown effect: {' '.join(unknown)}")
    if bool(o.effects) == o.sheet:
        p.error("give either effect names or --sheet")
    if o.amount <= 0:
        p.error("--amount must be above 0")

    animated = o.animate is not None or o.frames is not None
    if animated:
        o.animate = o.animate or ["scroll"]
        o.frames = 24 if o.frames is None else o.frames
        if o.sheet:
            p.error("--sheet makes a still image; drop --animate and --frames")
        if o.frames < 2 or o.fps < 1:
            p.error("--frames must be 2 or more and --fps 1 or more")
    suffix = Path(o.output).suffix.lower() if o.output else ""
    if animated and o.output and suffix not in ENCODERS:
        p.error(f"animations can be saved as: {' '.join(ENCODERS)}")
    if not animated and suffix == ".mp4":
        p.error(".mp4 needs --animate or --frames")

    img = load(o.image, o.max_side or (480 if animated else 1600))
    stem = Path(o.image.rstrip(":")).stem
    tag = "sheet" if o.sheet else "+".join(o.effects)
    default = f"out/{stem}-{tag}-s{o.seed}"
    default += f"-{'+'.join(o.animate)}.gif" if animated else ".png"
    out = Path(o.output or default)
    out.parent.mkdir(parents=True, exist_ok=True)

    try:
        if animated:
            save_animation(render(img, o.effects, o), out, o.fps)
        elif not o.sheet:
            save(bend(img, o.effects, o), out)
        else:
            with tempfile.TemporaryDirectory() as d:
                tiles = []
                for name in ["original", *AUDIO, *FAULTS]:
                    tile = Path(d, f"{name}.png")
                    save(img if name == "original" else bend(img, [name], o), tile)
                    tiles += ["-label", name, str(tile)]
                h, w, _ = img.shape
                cell = f"400x{max(1, min(400, round(400 * h / w)))}+6+6"
                # Some ImageMagick installs have no usable default font, so ask fontconfig.
                font = run(["fc-match", "-f", "%{file}", "sans"]).decode()
                run(["magick", "montage", "-font", font, "-pointsize", "18", "-fill", "#eee",
                     "-background", "#111", *tiles, "-tile", "4x", "-geometry", cell, str(out)])
    except Undecodable as e:
        sys.exit(str(e))
    print(out)


if __name__ == "__main__":
    main()
