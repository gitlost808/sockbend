# sockbend

Experiments in circuit-bending images in software.

```sh
./bend.py photo.jpg echo                     # one effect
./bend.py photo.jpg desync echo cross-wires  # a chain, applied left to right
./bend.py photo.jpg --sheet                  # every effect on one contact sheet
./bend.py -h                                 # all effects and options
```

Needs Python with numpy, ImageMagick 7, ffmpeg (with libx264 and libwebp for MP4
and WebP) and fontconfig (for sheet labels).
Results go to `out/`. The same seed and settings repeat a result.

![Each effect applied to ImageMagick's built-in logo](docs/sheet.png)

The flat logo shows what each effect does to shapes. Photos with gradients give
much richer colour damage.

## Four ways in

| Approach | What gets bent | Effects | Character |
|---|---|---|---|
| Sonification (SoX-style) | Pixel bytes played through audio filters | `echo` `flanger` `phaser` `chorus` `tremolo` `vibrato` `crush` `bass` `highpass` `reverse` | Ghosts, waves, smears along scanlines |
| Digital circuit faults | Data lines, address lines, clock, memory | `stuck-bit` `cross-wires` `address-swap` `feedback` `clock-drift` `bit-rot` | Posterised colour, scrambled blocks, shear |
| Analog video faults | Sync and chroma of a TV-like signal (approximated) | `desync` `composite` | Fringes, tearing, hue drift |
| Compressed data | JPEG scan bytes | `jpeg-rot` | Block shifts and colour casts that run downward |

## Animation

![Echo and channel desync with the picture scrolling through them](docs/loop.gif)

```sh
./bend.py photo.jpg echo --animate rate
./bend.py photo.jpg composite desync --animate scroll --animate amount -o out/loop.mp4
```

The output is a loop: GIF by default, or `.webp` / `.mp4` from the `-o` name.

| `--animate` | What changes | Works on |
|---|---|---|
| `scroll` (default) | The picture moves through the damage | All but `stuck-bit`, `cross-wires`, `desync` |
| `amount` | Faults swell and fade | Circuit and video faults, `jpeg-rot` |
| `rate` | Delays stretch and shrink | Audio effects except `crush`, `reverse` |
| `seed` | New random faults in each frame (stutter) | Circuit and video faults, `jpeg-rot` |

Repeat `--animate` to combine them. `--frames` (default 24) and `--fps` (default
12) set the length. Animations are shrunk to 480 px unless `--max-side` says
otherwise. The script warns if nothing moves.

## Things to play with

- **Chain order.** `crush echo` and `echo crush` differ. Start with one damaging
  step, then add a smearing one.
- **`--rate`** (audio). Delays are set in time, so the rate decides how many
  pixels they span.
- **`--layout planar`** (audio). Processes all red, then green, then blue, so
  echoes stay in colour planes instead of tinting neighbours.
- **`--format mulaw|alaw|s16le`** (audio). Reads the same bytes as another sample
  type. This changes the colours drastically; `s16le` is the noisiest.
- **`--channels 3`** (audio). Filters every third byte as its own signal.
- **`--amount`** and **`--seed`** (circuit and video faults). Strength, and which
  wires get hit.
- **Your own filters.** Add any length-preserving or near-length-preserving ffmpeg
  audio filter to `AUDIO` in `bend.py`.

## Not built here

- **Real SoX.** It has effects ffmpeg lacks, such as `reverb`. Untested here:

  ```sh
  magick in.png -depth 8 rgb:body.raw
  sox -t raw -r 44100 -e unsigned -b 8 -c 1 body.raw -t raw bent.raw reverb 60
  # The result must be exactly as long as the original: trim, or pad with zeros.
  truncate -s "$(stat -c %s body.raw)" bent.raw
  magick -size "$(magick identify -format %wx%h in.png)" -depth 8 rgb:bent.raw out.png
  ```

- **Audacity.** The same trick by hand: *Import > Raw Data*, apply an effect to a
  selection, export as raw. Good for bending only part of an image.
- **Video.** Run the effects over frames and change the seed or settings over time.
- **PNG filter bytes.** Decompress the image data, change the filter-type byte at
  the start of chosen rows, then recompress to get streaks.
- **Hardware.** Old toy cameras, video mixers and composite-video gear can be bent
  physically. Stick to low-voltage battery devices: CRTs, mains-powered equipment
  and camera flash capacitors can deliver dangerous shocks.

## Further reading

- [SoX users list: glitching images with SoX](https://public-inbox.org/sox-users/yw1xo9hubbiv.fsf@mansr.com/t/)
- [plexus: SoX image-bending shell script](https://gist.github.com/plexus/f297cc875191d785eccadd093ec6c006)
- [Smith College: databending with Audacity](https://sites.smith.edu/project-resources/?p=2822)
- [Nick Briz: databending BMP files](https://nickbriz.com/databending101/bmp.html)

## License

[0BSD](LICENSE): use it for anything, no attribution needed. The ImageMagick logo
shown in `docs/sheet.png` belongs to the ImageMagick project and is not covered.
