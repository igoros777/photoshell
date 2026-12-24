# move_rejects.sh

`move_rejects.sh` moves rejected shots out of a shoot into `<shoot>/_rejects/`, keeping each file's path below the shoot. A shot (a RAW, its JPG and the RAW's XMP sidecar) moves whole or not at all. Nothing is overwritten and nothing is deleted.

The web UI's Cull runs it for **Move N rejects…**: one run you can undo in Runs (Undo moves every file back).

## Why This Script Exists

Culling before Lightroom means the rejects should leave the shoot before Lightroom imports it. Moving them by hand splits pairs: a NEF moved without its JPG, or a sidecar left behind. Deleting them is final. `_rejects/` keeps them, out of the way: outside `originals/`, so a Lightroom import of `originals/` with its subfolders doesn't pick them up, and hidden in PhotoShell like Blur's output.

## Usage

```bash
scripts/move_rejects.sh --root "/photos/2026-10-10 Winterthur" --shots-from shots.tsv
```

| Option | What it does |
|--------|--------------|
| `--root DIR` | The shoot (or folder) the shots are in. `_rejects/` is made in it. |
| `--shots-from FILE` | One shot per line: its files' paths, separated by a TAB. |
| `--files-from LIST` | Only shots whose files are all listed in LIST (one path per line); a shot with a file missing from LIST isn't moved. The web UI passes the run's files. |
| `-n`, `--dry-run` | Show what would move; move nothing. |

`<root>/originals/photo_cameras/Z9/photos/jpg/DSC_1307.JPG` goes to `<root>/_rejects/originals/photo_cameras/Z9/photos/jpg/DSC_1307.JPG`, its NEF to `…/_rejects/…/raw/DSC_1307.NEF`, and `DSC_1307.xmp` with the NEF.

## A Shot Moves Whole Or Not At All

Before moving a shot, the script checks every file and every destination. The shot stays where it is, reported with `[FAIL]`, when:

- one of its files is missing, or outside `--root`;
- it's already in `_rejects/`;
- with `--files-from`, one of its files isn't listed;
- a name it needs in `_rejects/` is taken (a file of that name was moved there before). It's never renamed `(2)`: a second `DSC_1307.JPG` in `_rejects/` would be a different photo with the same name, and that's for you to sort out.

If a move fails part-way (a read-only folder, a full disk), the files of that shot already moved are moved back. Each move, and each move back, is printed as a `@@rename` line, so the web UI's run record knows where every file is.

Stopping the script (Cancel in the web UI) finishes the shot being moved, then stops: no shot is left split.

## Exit Codes

| Exit | Meaning |
|------|---------|
| 0 | Every shot was moved. |
| 1 | A usage error: a missing option, no such folder or file. |
| 3 | Some shots weren't moved (see the `[FAIL]` lines); the others were. |
| 143 | Stopped; the shots not reached stay where they are. |

## Getting Them Back

In the web UI, Runs › Undo on the Move rejects run moves every file back to where it was, sidecars included. A file whose old name has been taken since is left in `_rejects/` and reported.

`_rejects/` can be opened in PhotoShell like any folder (the grid, the viewer), and its photos edited there. PhotoShell never deletes it; delete it yourself when you're sure.
