# cull_index.py

`scripts/lib/cull_index.py` scores photos for the web UI's Cull tab: how sharp each one is, a fingerprint of how it looks (to find near-duplicates), when it was taken, and where its focus point is. The scores are kept in the culled folder's `.photoshell/cull.json`, so a folder is scored once. The photos are only read.

The web UI runs it when you open the Cull tab ("Preparing the cull: 212 of 352 shots"). You can also run it yourself:

```bash
python3 scripts/lib/cull_index.py "/photos/2026-10-10 Winterthur/originals/photo_cameras/Z9/photos"
```

## Options

| Option | What it does |
|--------|--------------|
| `FOLDER` | The folder to score. Its index is `FOLDER/.photoshell/cull.json`. |
| `--files-from LIST` | Score only the files listed in LIST, one path per line (absolute, or relative to FOLDER). Files outside FOLDER are left out with a warning. Default: every photo below FOLDER, leaving out hidden folders and `_rejects`. |
| `--workers N` | Photos scored side by side (default: the number of CPUs, at most 8). |
| `--retry-errors` | Read again the photos that couldn't be read before (the Cull's **Try again**). |

## What Each Photo Gets

| Score | How |
|-------|-----|
| Sharpness, 0–1 | The variance of the Laplacian (how much fine detail the photo has), shown as `v / (v + 1000)`. It's measured on the same reduced image Blur uses (at most 2048 pixels on the long side), but it isn't Blur's own measure: Blur's takes about 9 s per Z9 frame, this one about 10 ms. Compare shots of the same scene, not different scenes. |
| Fingerprint | A 64-bit difference hash: the photo reduced to 9×8 gray pixels, one bit per pair of neighbours. Two shots whose fingerprints differ by a few bits look alike; blur and size don't change it. |
| Capture time | `DateTimeOriginal` with `SubSecTimeOriginal`, in seconds. A photo without one has none. |
| Focus point | The camera's AF point when the file records one (Nikon's `AFAreaXPosition`/`AFAreaYPosition`), turned upright. Otherwise the most detailed part of the frame (the sharpest cell of an 8×8 grid). The Cull's Z shows a 100% crop there. |

A camera RAW is read from its embedded JPEG (`JpgFromRaw`, else `PreviewImage`); without one, from the largest image in the file that Pillow can read. A RAW with nothing larger than a thumbnail (under 1000 px) gets an error entry rather than a score from the thumbnail.

## When A Photo Is Scored Again

A photo's scores stay while it's the same photo: the same size and modification time, or the same `DateTimeOriginal` and camera `Model`. Writing a star, a caption or GPS into the file keeps its scores. A different photo copied over it (another capture time) is scored again.

A file that can't be read gets an error entry and isn't retried until it changes, or until you ask (`--retry-errors`; **Try again** in the Cull).

## Output And Exit Codes

Each scored photo prints a progress line (`@@progress {"i": 3, "n": 30, "file": "jpg/DSC_1309.JPG"}`), and a summary at the end.

| Exit | Meaning |
|------|---------|
| 0 | Every listed photo has scores. |
| 3 | Some photos couldn't be read (`[FAIL]` lines); the rest were scored. |
| 1 | A usage error: no such folder, a bad option. |
| 143 | Stopped (Cancel in the web UI). What was scored is kept; the next run scores the rest. |

`cull.json` is always written whole: every 20 photos and at the end, through a temporary file in `.photoshell/`. Entries for files that are gone are dropped.

## Speed

30 Z9 JPGs (45 MP) score in about 2.5 s on 8 workers. A folder already scored takes a fraction of a second.
