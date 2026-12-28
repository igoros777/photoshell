# Changelog

## 2.9.1 — 2026-12-27

### Smaller fixes from the last three releases' reviews
- **Ask the critics:** Argue it out stays offered for a critic that missed round 2 (only it is asked again), and arguing on an earlier review keeps it shown; closing the dialog leaves a run going and the panels still update; the grid counts shots (a RAW beside its JPG is one); "Every critic abstained" and "(no finished edit)" say what happened; photos whose capture details couldn't be read are named in the dialog; round 2 for the social feed sees the feed-size copy too; a change to the request settings asks afresh (answers you have stay valid); an answer that was billed but unreadable counts against the cap; a finished-edit estimate no longer re-reads the shoot each time.
- **One frame I nearly missed:** at the cap the reveal shows the reviews there are; a brief with ":" in its name works; over the cap says to choose 10 rounds or raise the cap; Escape in the why box leaves the box; a picture gone mid-round says so; a burst of look-alikes widens to ten minutes; a library inside a folder called panoramas isn't excluded; an unscored pick says so; Pano2 and Panorama1 count as merges; the social estimate includes the feed copy; bad requests are refused cleanly.
- **Portfolio review:** click a frame worth another look to see it large, and open **Why the critics liked it**; near-duplicates of any kept frame are left out; stock and print folders match as words; pixel measures are kept when the cap stops the look; example pairs come from each shoot in turn; a review holds only the shoots you ticked.

## 2.9.0 — 2026-12-27

### Portfolio review
- **Portfolio review…** (the header, for a folder of shoots or a shoot): what you keep against what you shoot, across shoots. Each burst (the Cull's scenes: seconds apart and alike) counts once; a burst is kept when one of its frames has a finished edit, five stars or the flag. Opt-in, with the cost shown first; the Cull scores the frames it hasn't yet, for free, before the estimate.
- **The pattern, within shoots:** saturation, tonal range, crushed shadows and where the sharpness is (measured locally), and horizon, subject size, a foreground anchor, weather, people, empty space and symmetry (one blind look per burst by an inexpensive model, at 768 px). Every share comes with its count and denominator; "⚑ disproportionately kept" (1.5× with ten or more kept bursts) shows example pairs from the same shoot; shoots with nothing exported are listed as not compared; a `portfolio` folder beside the shoots is a reference column.
- **Up to 20 frames worth another look:** not exported, judged by the three critics for the uses you choose — a strong fit for another use than your usual one (preset from where your exports went), a credible minority favourite, a stylistic departure — each with what your usual pick does better and what this one offers instead.
- **A field exercise** from the clearest habit, naming the shoot to revisit.
- A cap per review (Settings › AI › Critics, default $15.00); measurements and answers are kept and never asked for again; Stop keeps what's done; shoots with nothing kept aren't measured; one review at a time per folder. Nothing is written to a photo. Reviews are kept in the folder's `.photoshell/portfolio_reviews.json`.

### Also
- The critics' "Portfolio or sequence" use now says it isn't available yet (it needs neighbouring frames).
- Finding a shoot's picks (nearly missed, the portfolio review) reads its exports' and originals' EXIF in one batch and walks its originals once; the Cull no longer reads every frame's EXIF to say a folder isn't scored yet.

## 2.8.0 — 2026-12-27

### One frame I nearly missed
- **Nearly missed…** (the Cull's toolbar, the grid's selection): each of a shoot's picks — its finished edits, five stars and flags — beside another frame from the same moment or nearby, **blind**: the same size, sides at random, both as the camera took them, nothing saying which is the pick. Vote A, about the same or B (← = →) and say why; then the pick is revealed with the three critics' reviews of both for the chosen use, and what came of it is recorded.
- **The challenger:** a shortlist from the pick's own camera (another take of the moment first, then within ten minutes; never a near-duplicate, a soft frame, a reject, `_rejects/` or `panoramas/`), and one inexpensive critic picks the strongest for the use without seeing the pick (Settings › AI › Critics › Challenger chooser). Pano and HDR exports are left out.
- **The tally** per session and per shoot ("You kept your pick 7 of 10 · chose the other frame 2 · about the same 1"); picks not played yet come first, a replayed pick gets a new challenger.
- Cost shown before a session and capped for the whole of it; the Cull scores the shoot's frames first where needed. Nothing is written to a photo; sessions are kept in the shoot's `.photoshell/nearly_missed.json`.

### Also
- The critics' estimate on exports no longer reads a whole shoot's EXIF each time (minutes → seconds on a large shoot on a Windows drive).

## 2.7.0 — 2026-12-27

### Three critics and fitness for use
- **Ask the critics…** (the viewer, the grid's selection, the Cull's toolbar): Claude, GPT and Gemini each judge one picture of a shot **blind and independently**, for the uses you choose — fine art and commercial stock by default; advertising, editorial, travel, large print, wildlife, social feed, wallpaper, or a brief of your own (audience, placement, aspect ratio, must-haves). One request per critic per shot, all uses in it; the three run in parallel.
- **Side by side, never averaged:** per use each critic's score, the range and the flags (**⚑ split** at a spread of 3 or more, **⚑ framing**, **⚑ opposite reads** on the same part of the frame), the agreement, the strongest dissent, one experiment to try (a crop drawn over the photo) and where the frame **works best**. Missing answers show as missing; one reply is a single opinion. In the viewer's side panel and the Cull's **Critics** drawer.
- **Argue it out:** a flagged use's critics see each other's answers, anonymised and shuffled, and make the case for the opposing reading. Both rounds kept.
- **The picture judged:** the camera preview or the finished edit (the shot's export, found by capture time even after a rename), upright, whole, sRGB, without metadata; its SHA-256 is recorded. Nothing about the photo goes with it: no name, rating, caption, place, camera or date.
- **Cost:** an estimate before every run, a cap per run (default $5.00; about $0.18 a shot for two uses with the default critics), consent asked once, answers reused at no cost when the same picture is asked about again.
- **What came of it:** Changed my pick / New edit / Another use / I disagree, tallied per shoot.
- **Settings › AI › Critics:** each critic's model, the split threshold, the cap, consent, saved briefs and your own text per use (what to examine, what to return).
- Reviews are kept in the shoot's `.photoshell/critics.json`, one history per shot for the original and its export. Nothing is written to a photo.

### Also
- Every cloud model now gets colour-managed pictures: an Adobe RGB photo is converted to sRGB before it's sent (Annotate and Rank with AI too).

## 2.6.0 — 2026-12-26

### Protect RAW originals
- **Nothing PhotoShell does changes a camera file** (Settings › RAW edits › **Protect RAW originals**; on for a new installation, offered once by a notice after the upgrade). A RAW's edits — the viewer, the Inbox and every step that writes metadata — go to its XMP sidecar (Lightroom's develop settings kept); a DNG is left alone. Checked byte for byte on a Z 9 NEF.
- **Refused before it starts:** a run that would change an older shoot's RAW without a sidecar (a new one could reset Lightroom's develop settings) or a DNG doesn't start; the dialog offers **Allow sidecars for this shoot**, **Allow edits inside DNGs**, **Leave these out and run** or Cancel. Allowed shoots are listed in Settings › RAW edits. Each script stops on its own too (exit 4, `@@refused` lines).
- **Hidden in PhotoShell:** clearing a value the RAW itself holds hides it instead (the viewer: **Restore**); hidden fields are left out of badges, searches, the catalog, the map, the AI's context, exports and the steps' checks. A value another app writes into the sidecar afterwards: **Keep hidden** or **Use the new value**.
- **Preview** says where each change goes (→ the sidecar) and which files are refused. **Undo** restores sidecars and markers together; undoing a run made before protection that wrote into camera files asks first, as does its redo.
- **Copy without location** (beside Copy selected to…): copies without GPS or place names, each read back and any leftover named.
- Steps: Summary skips protected camera files (its EXIF fields have no place in a sidecar); Scrub refuses them; Geo Rename keeps the old name in the sidecar; Consistency and Sync read what PhotoShell shows (the sidecar's values, hidden fields left out) — with protection off too.

## 2.5.0 — 2026-12-25

Cloud vision models, when you add a provider's key: Anthropic (Claude), OpenAI (GPT), Google (Gemini).

### Cloud AI
- **Settings › AI:** a key per provider (Save, Test, Remove), stored encrypted with its key in `~/.config/photoshell/key`; never shown back. Environment keys work too. `cryptography` is now a requirement.
- **Annotate on a cloud model:** the steps' Model menus list Claude Haiku 5.5 / Sonnet 5.6 / Opus 5.6, GPT-5.4 nano / mini / GPT-5.5 and Gemini 3.1 Flash-Lite / 3.8 Flash / 3.1 Pro, with a cost estimate for the run. Each photo goes up once (at most 1,568 px, without its metadata) for caption, keywords and headline together, four at a time, with the place (photo summary, else Geocod.io or the offline places for its GPS, else the Location Fallback) and its camera settings as text. Inbox, Overwrite, copies, sidecars and Undo as before; no Ollama needed; the Log says what it cost.
- **AI search** can use a cloud model (only the query is sent): Settings › AI › AI search uses.
- **Rank with AI** (new): 2–10 shots of a scene, from the Cull's toolbar (its 10 sharpest not rejected) or the grid's selection. Scores for composition, light, subject & moment and technical quality, a reason per photo, a summary, a score table and score bars; Pick #1 (undoable). The last ranking of a set is kept beside the photos.

### Also
- The local (Ollama) Annotate steps get a photo's place from the reverse geocoder when it has GPS but no photo summary.
- The Annotate script's `--print-prompt` prints the prompt a run would use.

## 2.4.3 — 2026-12-25

### Pipeline
- **A note above Run when photos lack GPS.** With a step that uses GPS in the pipeline (the three Annotate steps, Extract Photo Summary, Geo Rename, GoPro Geo Rename), no GPS step (GPS Gap Fill, Set GPS Location, Sync EXIF & Rename) and some photos without GPS, the left column says "12 of 40 photos have no GPS" (of the selected photos, with a selection) and which steps will run without their place, or that they'll get the Location Fallback. **Add GPS Gap Fill**, **Show them** (the photos without GPS) and **×** (until the steps or the folder change). It never stops a run, and it counts every photo the run covers, in subfolders too.
- It replaces the "Photos missing GPS coordinates" advisory, which only looked at 30 photos in the top folder, only at Validate or Run, and missed Annotate - Headline and Set GPS Location.
- **More order warnings:** Set GPS Location placed after the Annotate steps or GoPro Geo Rename, and Sync EXIF & Rename placed after the Annotate steps, Geo Rename or GoPro Geo Rename, are now flagged like GPS Gap Fill was. (Sync also clears an export's tags before copying the camera's: after Annotate it would erase the new text.)

## 2.4.2 — 2026-12-25

### Inbox
- **Approving shows how the save is going.** Approve and Approve all used to show a short "Saving…" message and then nothing until the run finished, a minute or more for a large inbox. The Inbox's toolbar now says where the run is ("recording them for undo", "writing 12 of 80", "finishing up"), with a bar, and stays in view as the list scrolls; the cards being saved are dimmed, their Approve reads "Saving…", and they can't be edited until they're done. Approve all stays off while a save runs (a reload meanwhile used to turn it back on).
- **Undo in the "Approved" message shows too**: "Undoing the approval of 40 photos…" with a moving bar until it's done (it used to show nothing until "Approval undone").

## 2.4.1 — 2026-12-24

Fifteen small fixes left over from 2.3 and 2.4.

### Ingest and places
- **Ingest reads the card once per file and checks the copy on disk.** The card's hash is worked out while copying; the copy is synced to disk (and dropped from memory) before it's read back and compared.
- **Progress inside large files**: the bar and MB/s move during a long video, not only between files.
- A file skipped because the ingest records already have it passes its `name (N)` on, so a partner copied later gets the same number.
- **Two-letter codes shared by a country and a US state or Canadian province** (NL, PE, DE, IN…) now go by where the place is, when the offline places are installed: "Amsterdam, NL" is looked up offline as the Netherlands, "St. John's, NL" stays Newfoundland.
- A cancelled Offline places download leaves no `.geonames-*` folder behind, and a new download clears any a crash left.
- The pre-run checks (missing GPS, captions already there…) read a RAW's sidecar values.

### Cull
- The catalog leaves `_rejects` out, so the library's photo count matches what the page shows. Run **Update** once to drop rejects indexed by 2.4.0.
- Every file with a shot's name moves with it: a DNG made from the NEF beside the NEF+JPG pair, a TIFF beside a NEF.
- **Try again** for shots that couldn't be read (a file locked for a moment); they used to stay unscored until the file changed.
- A failed edit shows the shot as it's saved (two quick presses collapsed into one save could show the first press's stars).
- The viewer's **Similar** uses the Cull's Similarity setting.
- A RAW without an embedded JPEG is scored from its largest image, and is reported (not scored from a thumbnail) when it has nothing larger.
- At most two 100% crops are cut at a time (each decodes the whole frame), and with **Z** on a crop is asked for once you stop on a shot (one that fails is tried again); the index is pruned of missing files once at the end of a run; a cancel during the last save leaves no temporary file.

## 2.4.0 — 2026-12-24

The first pass after the card dump, before Lightroom: a Cull tab that puts a shoot's shots in scenes, marks the sharpest of each, rates and rejects from the keyboard on both files of a NEF+JPG pair, and moves the rejects out of the shoot in one step you can undo.

### Upgrading from 2.3.0
- **`_rejects` folders are hidden like Blur's output.** A folder named `_rejects` (any spelling on a Windows drive) is left out of the grid, the counts, both searches, the map, the inbox and whole-folder runs, with or without Show originals. Opening it works as for any folder. If you already keep photos in a folder of that name, rename it.
- **Rejects go to `<shoot>/_rejects/<the same path>`**, outside `originals/`, so a Lightroom import of `originals/` with its subfolders doesn't pick them up. PhotoShell never deletes them.
- **The Cull's sharpness isn't Blur's score.** It's measured differently (the variance of the Laplacian, 0–1) and is meant for comparing shots of one scene. The Blur step and its view are unchanged.
- **The grid's keys (`0`–`5`, `X`, `P`, `U` on the selection) act in the Thumbnails view only**, not under the Map or the Cull.
- Each culled folder gets `.photoshell/cull.json` (its scores).

### Cull
- A **Cull** tab beside Thumbnails and Map. A RAW and its JPG (or HEIC), in one folder or in `raw/` and `jpg/` side by side, are one shot; everything done to a shot applies to both files and the RAW's sidecar.
- Opening it scores the folder's shots once ("Preparing the cull: 212 of 352 shots", with Cancel): sharpness, a similarity fingerprint, capture time and the focus point. About 2.5 s per 30 Z9 frames; a reopened folder is instant, and writing stars or captions keeps the scores. `scripts/lib/cull_index.py` does it from the command line too.
- **Scenes**: consecutive shots at most **Gap** seconds apart (5) that look alike (**Similarity**, 10 bits of 64). **Group: by similarity** shows near-duplicate groups across the whole folder instead. Both regroup at once. The sharpest shot of each that isn't rejected is marked **★ best**.
- **Keys**: ←/→ within a scene, ↑/↓ between scenes (to their best), Home/End; `0`–`5`, `X`, `P`, `U` on the shot; **Space** opens the viewer; **Z** shows a 100% crop at the camera's AF point (Nikon) or the most detailed part; **Shift+X** rejects the rest of the scene. Every key is an edit through the page's queue, shown at once and put back if it fails.
- **Pick suggested best (N)** picks each scene's best in one run (5 stars when there's no library catalog). **Move N rejects…** moves every rejected shot, NEF, JPG and sidecar together, to `_rejects/` in one run, listed in the culled folder's Runs and undone there; a shot whose name is already taken in `_rejects/`, or one of whose files can't be moved, isn't moved at all. Command line: `scripts/move_rejects.sh`.
- **≈ N elsewhere** in "by time" mode jumps to a shot's near-duplicates in other scenes; the viewer lists a photo's near-duplicates under **Similar** where its folder was prepared.
- The ingest dialog's **Open for culling** opens the photos folder on the Cull tab. Opened on a camera's `raw/` or `jpg/` folder, the Cull works on the `photos` folder holding both, so pairs stay together.
- Keys pressed while the Cull is still preparing stay shown (they're saved as soon as the folder is free).

### Fixes and smaller changes
- **Thumbnails are upright.** A camera's embedded previews carry no orientation, so portrait frames (a Z9 held upright) showed sideways in the grid, the viewer, the map and the Cull. The thumbnail cache starts afresh once (thumbnails are made again as they're shown).
- Geo Rename keeps a file for a retry when Geocod.io couldn't be reached and the offline places have nothing nearby (it no longer names it as if there were nothing to find).
- The search results' metadata footer shows a RAW's sidecar values; **Copy selected to…** copies a RAW's sidecar with it, under the same `(N)` name.
- Ingest removes the temporary copies a killed run left in the shoot, and a new shoot that got nothing (a failed or cancelled ingest) isn't left behind as an empty folder.
- A failed Offline places update keeps the places you had.
- The catalog update after a run covers both where its files were and where they went (a move between folders, and its undo, no longer leave stale rows).

## 2.3.0 — 2026-12-24

From the card to Lightroom: a card goes into a shoot in one step, checked and without duplicates; stars and captions set on a NEF reach Lightroom through its XMP sidecar; and the geo steps work without a key, without a network and outside the US and Canada.

### Upgrading from 2.2.0
- **RAW edits go to XMP sidecars only for shoots PhotoShell ingested.** A proprietary RAW (NEF, CR3, ARW…; not DNG) that already has a sidecar (`DSC_0001.xmp`, from Lightroom, Bridge or PhotoShell) is now always edited in it, merged (Lightroom's develop settings are kept). A RAW that came in through **Ingest from card** gets a new sidecar. Every other RAW (your older shoots) is edited inside the file as in 2.2. **Settings › RAW edits** can send every new edit inside the file instead; an existing sidecar is used either way.
- **A sidecar's values win** wherever PhotoShell shows or searches a RAW: badges, the viewer, both searches, the catalog, the map, the inbox. Run a catalog **Build** once after upgrading so RAWs that already have a sidecar are indexed with its values (an Update re-indexes a RAW only when it or its sidecar changes).
- **Geo steps now work offline once the places are downloaded** (Settings › Places, about 10 MB from GeoNames). Without a key they're no longer off; Set GPS Location looks up "…, Switzerland"-style names offline first, and logs the place it found.
- **Set GPS Location (the CLI too) drops a stale XMP GPS copy on an EXIF write**, so a file never holds two positions; where EXIF can't be written and an older EXIF position can't be removed, the file is reported as failed (exit 3) and the run stays undoable.
- **The data folder** `~/.local/share/photoshell` (or `$PHOTOSHELL_DATA_DIR`) holds the new settings (`settings.json`) and the offline places (`geonames/`).

### Ingest from card
- **Ingest from card…** in the folder menu: the card (a drive letter is found through WSL's mount table; an unmounted one gets the mount command), a new shoot (date from the card, name, made with Create Project Folders) or an existing one, a **Preview** per camera (new, already there, left on the card, free space), then **Start** with progress, MB/s, ETA and Cancel, and **Open for culling**.
- Files are routed by camera (EXIF Model matched to the config's equipment names; an unknown camera is asked about and remembered) and type (`photos/raw`, `photos/dng`, `photos/jpg`, `videos/original`). Every copy is checked against the card (SHA-256) before it gets its name; nothing in the shoot is overwritten and nothing on the card is written. Shots already there (by capture time, camera and size; also renamed or in `_rejects/`) are skipped; a taken name gets `name (2).ext`, the same for both files of a pair.
- The ingest is recorded in the shoot's Runs with a manifest, and can't be undone. Command line: `scripts/ingest_card.sh` (`-n` previews).

### XMP sidecars for RAW
- Edits (viewer, grid keys, map, inbox) of a RAW with a sidecar, or ingested by PhotoShell, write the fields' XMP forms into the sidecar; undo removes a sidecar an edit made (if unchanged) or restores an existing one, and Runs › Changes shows a sidecar's fields under its RAW's name.
- Geo Rename moves a RAW's sidecar with it (and uses its GPS); Copyright, Scrub, Replace, Set GPS Location, GPS Gap Fill and Annotate keep an existing sidecar in line for the fields they change, and never create one.
- The viewer's full metadata has a **Sidecar** group. The web UI help has a "RAW files and sidecars" section on Lightroom's Read Metadata from Files.

### Offline places
- **Settings › Places:** download, update or remove the offline places; choose "Geocod.io, offline places as a fallback" or "Offline places only". Reverse lookups give the nearest town within 25 km; forward lookups the most populous match (accents and case don't matter; "of N places named …" when ambiguous).

### Fixes and smaller changes
- Undoing an older NEF edit after a newer one no longer reports the NEF's embedded-preview positions as "changed since" (they aren't recorded any more, and old records' are ignored).
- The inbox rechecks "changed since" when you approve: a field edited elsewhere after the page loaded is kept (and stays in the inbox, with a toast). Inbox keywords are chips, like the viewer's.
- The copies' badges (Instagram versions) update after a placement or an approval; a re-read tile gets its keyword, caption and GPS badges back.
- A run naming files in reference originals outside the open folder is refused; the scripts no longer walk into a shoot's `originals/` to find out it's skipped; a recursive run doesn't snapshot the originals its scripts skip; the map and copies are faster on large shoots.
- A suggest run's temporary exclude list is deleted when the run ends.
- An IPTC value cut inside a multi-byte character is reported as "too long for IPTC (kept whole in XMP)", not as not stored.

## 2.2.0 — 2026-12-23

Your exports are the work; the camera originals are reference. A shoot's `originals` folder stays out of the way unless you ask for it, the map follows what the grid shows and lets you drag photos onto it to geotag them, and the AI's captions, keywords and headlines wait in an inbox for you to approve.

### Upgrading from 2.1.0
- **A shoot's reference originals are hidden at the shoot level.** A folder named `originals` beside a folder named `processed` (Create Project Folders' layout) is left out of the grid, the counts, searches, the map, the inbox and whole-folder runs of the shoot — including steps' own "Include subfolders". Tick **Show originals (N)** above the grid to bring them back for the folder you have open (it isn't remembered). Opening `originals/` or a folder inside it works as before, Sync still reads the originals it copies EXIF and names from, and the catalog still indexes them. A run naming files in `originals/` while they're hidden is refused.
- **Annotate sends its text to the inbox by default.** Each Annotate step has "Send to the inbox (don't write the photos)", ticked — presets saved before 2.2 get it ticked too. Untick it to write the photos directly as before. In the inbox mode a photo whose field is already filled is asked about too (nothing is written until you approve), and a shoot-level run asks once per full export, not again for its copies.
- **Copies follow their full export.** Within a shoot, a photo in a folder named `full` under `processed/` is a full export; same-named photos elsewhere under `processed/` (Instagram versions, any extension) are its copies. Approving a suggestion or placing a photo on the map writes the same values to its copies, in the same run. Everything else (other steps, the viewer's edits, a copy you select on its own) acts on each file as before.
- **The map follows the grid**: the open folder and below (not only its own level), a search, or AI search results. `GET /api/gps_data` is replaced by `POST /api/map_points`.
- An edit whose copies lie outside the open folder is recorded at the shoot folder; the Runs tab of a folder inside the shoot lists it too.

### Map geotagging
- A **No GPS (N)** tray beside the map lists the photos without a position (a full export once, not its copies). Drag one onto the map to place it; select several (Ctrl/Cmd-click in the tray, or in the grid) and drag one of them to place them all.
- **Drag a marker** to move a photo; **click a cluster** to select its photos in the grid.
- **Place selected photos…** puts the map in pick mode: click the point, or press **Enter** for the centre crosshair; **Esc** cancels. Drag is never the only way.
- Each placement is one edit (EXIF GPS with N/S/E/W references, or signed XMP where the EXIF can't be written, as with some Nikon Z exports), rounded to 6 decimals: it waits behind a run in the folder (the map says so), shows "Placed N photos · Undo" and folds into Runs.

### AI inbox
- An **Inbox** tab in the bottom panel (with a count): one card per photo with, per field, what the photo has now and the suggestion to edit — keywords start as the photo's keywords plus the new ones. **Approve** writes the ticked fields, **Discard** drops them, **Approve all (N)** asks first and is one run with one Undo; a field changed since it was suggested is marked and left out of Approve all. A filter shows one field.
- The **viewer** shows a pending suggestion under its field: **Use** writes it (and to the copies), **Dismiss** drops it.
- Suggestions live beside the photos (`.photoshell/inbox.json` in each photo's folder), so they're found however the shoot is opened, and follow renames. Undoing an approval puts the photo back but doesn't bring the suggestion back.
- Scripts: `annotate_photos_with_ollama.sh --suggest` prints `@@suggest` lines instead of writing; `--exclude-from FILE` leaves listed photos out. `edit_metadata.sh` gains `--gps LAT,LON`, `--clear-gps` and `--values-from FILE` (each photo its own values, one run).

### Fixes and smaller changes
- A full catalog Build replaces a damaged catalog (it says the old picks couldn't be kept).
- Edit metadata reports a value IPTC cuts at its length limit as "too long for IPTC (kept whole in XMP)"; a headline of "-" is stored.
- Undoing a pick, and picks following renames, wait for a catalog Build or update.
- Preview checks an edit request like Run (a clean error, not a server error); a keyword with a NUL byte is refused.
- A copy job that crashes is reported as failed.
- `rating:0`, `rating:<=N` and rating ranges count unrated photos as 0 stars.
- Set GPS Location's preview no longer copies each photo to the temp folder.
- The inspector's stars handle a rating above 5; the viewer keeps its photo when the grid reloads after a run (or closes if it's gone); a coverage chip adds its step at its recommended place.

## 2.1.0 — 2026-12-22

Look at a photo full size and fix its headline, caption, keywords, stars, reject and pick in place — every change recorded and undoable — and build the pipeline as an explicit ordered list.

### Upgrading from 2.0.0
- **Space opens the viewer** (it used to toggle the photo's selection): use **Ctrl/Cmd+Space** or Ctrl/Cmd-click to select. A double-click and the inspector's **Open** open the viewer too; the old preview window remains for the map.
- **Steps run in the order the pipeline lists them**, not the order you ticked them: a new step goes in at its recommended place, and you can drag it. **Presets now keep their order**; an older preset gets the recommended one.
- **Picks need the library**: they're kept in the library catalog (XMP has no pick flag). Set the library in Settings and build its catalog to use `P`, `is:pick` and the pick badge. Stars and reject are written into the photos and work anywhere.
- **RAW files get their stars written into the file**, like every other PhotoShell step (no sidecars). Lightroom and Bridge read stars on proprietary RAW files from `.xmp` sidecars only, so they won't show stars set here on those files.
- **Removed endpoints** the page no longer used: `POST /api/search`, `POST /api/search/structured` (and its status), `GET /api/catalog/search`, and `/api/ai_search` without a `scope`. The command-line `scripts/search_exif_iptc.sh` is unchanged.
- **Folders named `analyzed` or `scenes`** are hidden only when they hold Blur's output (`NNNN_<name>` files; `scene_NNNNNNNNNN` folders); a folder of your own with one of those names is listed now.
- **The first catalog Update after upgrading reads every photo again** (once), to pick up the star ratings already in your files (from Lightroom or Bridge).
- `/api/copy_files` runs as a job (202 with its id; the result comes from `/api/status`). The library's coverage in Library scope needs its catalog.

### Viewer and editing
- **Viewer** (Space, double-click, or Open): the photo at 1600px; ←/→ through the grid's photos (loading further pages), Home/End; Rotate (view only) and Download; every tag grouped as Camera, Exposure, GPS, IPTC, XMP, File, Other, with a filter.
- **Edit in place:** headline, caption and keyword chips (Enter or leaving the field saves, Esc reverts), stars, reject and pick. Each field is written in its IPTC and XMP forms; caption never touches `EXIF:ImageDescription`. A file type that can't hold a field (WebP, GIF: no IPTC) is reported. **Ctrl/Cmd+Z** undoes the last change made in the viewer.
- **Every edit is a run** (the hidden Edit metadata step, `scripts/edit_metadata.sh`): recorded, listed in Runs and undoable. Edits go through one queue in order; an edit made while a run holds the folder waits for it.
- **Stars, reject and pick, as in Lightroom:** `0`–`5`, `X`, `P`, `U` on the viewer's photo or on the grid's selection (one run for all of them). Tiles show a flag, a reject mark (and dim the photo) or ★N; the inspector shows them; a **Rated** chip filters to the photos with stars. Search: `rating:>=3`, `rating:1..3`, `has:rating`, `!rating`, `is:reject`, `is:pick`.
- **Picks** live in the library catalog, recorded as runs (undo and redo), follow renames and survive catalog updates; a full Build now builds into a new file and swaps it in, so searches during a rebuild use the old catalog.
- **Runs** fold consecutive edits into one "Edits · N photos" row; a pick's changes read "Pick: no → yes".

### Pipeline builder
- The steps that will run, numbered, in run order. **+ Add step** lists every step by group with its description and inserts it at its recommended place; drag, ↑/↓ or Alt+↑/↓ reorder; × removes; the name opens the settings. Order warnings mark the rows involved.
- Presets save the order and apply steps the way a click does (step numbers and warnings update).

### Fixes and smaller changes
- Undo: shows its progress and can be cancelled (what it restored is recorded); rename chains are undone newest first; a file another photo has taken the name of is left alone; undoing a project's undo marks the project "redone".
- Runs: Delete is refused while the run is being undone, and deleting an undo clears its original's "Undone"; a damaged `run.json` no longer breaks the listing; the listing is cached until a record changes (cheaper polling of project folders).
- A project whose subfolders can't keep undo records asks before running without undo; so does a record that can't be created.
- Sync EXIF & Rename through a symlinked folder restores the kept export byte for byte on undo.
- Locks fold letter case on case-insensitive disks; the busy toast's "Show" opens the folder of the running job.
- Set GPS Location's preview lists the XMP rows the run writes when EXIF can't be written.
- Stored scope/view/drawer tab are checked; Esc closes an open dialog before clearing the selection; the selection follows photos a run renamed; the library check compares normalised paths.
- Copy runs as a job with progress; an unwritable destination is reported per photo.
- Summaries reuse the per-file cache; the Update Catalog step takes its catalog's lock; Unicode folder names match in either normal form; number filters reject NaN/Infinity.
- Fixed: any step change re-enabled the Geo steps when `GEOCODIO_API_KEY` is missing.

## 2.0.0 — 2026-12-22

A photo-centric workspace. The photos fill the middle of the screen; you select photos and run steps on exactly those — in one folder, across subfolders, or across shoots found by searching the whole library — with a preview first and undo afterwards. One search bar replaces the four-tab search panel, and the library catalog keeps itself up to date.

### Upgrading from 1.9.0
- **The Search panel is gone.** Its four tabs are replaced by the search bar above the photos:

  | 1.9.0 | 2.0.0 |
  |---|---|
  | Structured tab | `camera:`, `lens:`, `iso:>3200`, `f:2.8..5.6`, `date:2025-06`, `has:gps`, `!caption`, or `tag:Name=value` / `tag:Name~regex` for any field |
  | Text tab: regex, EXIF-only / IPTC-only | `/regex/`, `exif:word`, `iptc:word` |
  | Text tab: video media type | `type:video` |
  | Text tab: fuzzy matching (fzf) | dropped; suggestions while typing replace it |
  | Text tab: "Copy matches to…" | "Copy selected to…" on the selection |
  | Catalog tab: quick search and filters | the search bar in **Library** scope |
  | AI Search tab | the ✨ button and its menu |
- **Catalog actions moved to Settings** (gear in the header): set the library folder once, then Build, Update, Prune or Remove its catalog there. Builds target the library only.
- **Folders show the photos in their subfolders too** (each labelled with its subfolder). Tick **This level only** for the old view. With nothing selected, Run acts on every photo-holding folder below the open folder, at any depth (1.9.0 only looked one level down, and only when the folder itself held no photos).
- **Contact Sheet, Create Project Folders and Update Catalog run once on the open folder** in a run across folders (Create first, the others last; the contact sheet covers the whole project), not once per subfolder.
- **A selection across folders locks the folder holding them all** (the open folder, or the library for a library selection) while it runs. A selection run is always recorded at the open folder (or the library), so the Runs tab lists it.
- **Consistency Audit with "fix" asks first when photos are selected:** it changes every photo in its folders, not only the selected ones.
- **Catalog builds no longer lock photo folders:** they lock the catalog file, so runs and indexing don't wait for each other. Existing catalogs are upgraded in place (new columns are added) on the next update.
- The old metadata-coverage strip and the photo summary line under each thumbnail are gone: the coverage chips and the inspector show that now. `Esc` with photos selected clears the selection (it cancels a run only when nothing is selected).

### Workspace
- **Layout:** header (open folder with recent folders, photo count, GPS share, dates, library state, settings), the steps on the left with **Run and Preview always in view**, photos in the middle, the clicked photo or step on the right (collapsible), and **Runs / Log / Preview** in a bottom panel that opens when something happens and remembers its height.
- **Remembered between visits:** the last folder and 10 recent ones, the library, the view (Grid / Map / Blur), the search and its scope, and the panel layout.
- **Checks and advisories** move to a badge in the header (with toasts) instead of cards above the photos.

### Photos and selection
- **Grid:** the folder and everything below it, 200 photos a page as you scroll, with badges for GPS, caption, keyword count, RAW, video, Blur score and stock-check results; file names shortened in the middle.
- **Select** with click, Shift-click, Ctrl/Cmd-click, Ctrl/Cmd-A (every matching photo, also ones not loaded yet), Esc, or the keyboard (arrows, Space, Enter). **All · None · Invert · Copy selected to…** in the selection bar.
- **Run and Preview act on the selection.** The button says what will happen ("Run 2 steps on 3 photos"). A selection across folders becomes a project run with one undoable record per folder. Preview now covers exactly the photos the run would.
- **Inspector:** the clicked photo's preview, a one-line camera summary (camera · lens @ focal length · aperture · shutter · ISO · date · place), headline, caption, keywords and GPS; or the clicked step's settings.
- **Coverage chips:** GPS 13/21 · Caption 0/21 · Keywords 2/21 · Headline 0/21 over the folder and below; a chip shows the photos missing that field, and "▸ Annotate" / "▸ Fill GPS" ticks the step that fills it in and selects those photos.
- **Copy selected to…** copies photos into another folder without ever overwriting ("a (2).jpg").

### Search
- **This folder** or **Library**, narrowed by folder names: `in:2025 fountain`, `in:"Longwood Gardens" sunrise` (every `in:` term must appear in the folder path below the library; `%`, `_` and other characters are literal). Typing `in:` suggests folder names; `camera:` and `lens:` suggest values seen.
- Library results show each photo's folder as a link that opens it; photos indexed but since moved or deleted show as missing and can't be selected.
- "This folder" uses the library catalog when the folder is indexed and otherwise reads the photos (with the same matching rules either way).
- **✨ AI search** works within the same scope and folder limits.

### Library catalog
- Records each file's modification time; **Update** re-indexes new and changed photos and drops deleted ones within the folder it's given.
- **Kept fresh in the background:** opening a folder inside the library updates it, and every run (and undo) updates the folders it changed.

### API
- New: `GET /api/photos?recursive=1&badges=1&media=all`, `GET /api/folder_summary`, `GET /api/photo_folders`, `POST /api/query`, `GET /api/query/folders`, `POST /api/catalog/update`, `POST /api/copy_files`, `GET /api/file_metadata?group=summary`.
- `/api/run` and `/api/runs/<id>/undo` take `library` (re-index after); `/api/preview` takes `files`; `/api/ai_search` takes `scope`, `folder`, `library`, `in` and `this_level`; `/api/catalog/status` reports `modified`.

### Fixes
- Blur's parallel scoring no longer garbles a result when a file name contains a line break (each worker writes its own record).
- A run the server refused (busy folder, invalid request) no longer leaves Run disabled.

## 1.9.0 — 2026-12-22

Changes can now be previewed before they happen and undone afterwards, and each folder keeps a history of its runs. Undo restores EXIF, IPTC and XMP fields and file names exactly; embedded data a step deletes outright (a thumbnail, maker notes) is reported as not restorable.

### Upgrading from 1.8.0
- **Runs leave a `.photoshell/runs/` folder** in each photo folder they work on: the run's log and what it changed (metadata only, never pixels). It is pruned after 90 days or 50 runs; Sync's kept exports after 14 days.
- **Runs made before 1.9.0 can't be undone** (they have no record).
- **A second run on a busy folder is refused** (also a preview or undo, and a run in a folder being backed up). The UI shows a "Show" link to the running one.
- `/api/undo` and `/api/undo/check` (the old exiftool `_original` restore) are gone, and `/api/log` takes `since=<line>` instead of a byte offset.

### Preview
- **Preview** dry-runs the selected steps and shows each photo's field: now → would become, and renames. Nothing is written and no model is called. Untick photos, then **Apply to N photos** runs the same steps on the ticked ones only.

### Runs and undo
- **Runs panel:** every run for the folder (and a project folder's subfolders), its log, and exactly what it changed. It survives reloads and restarts; a run still working after a reload is picked up again.
- **Undo this run** puts back every changed field and reverses renames; anything edited since is left alone and listed. Undo can be undone. Sync's undo is byte-exact (it keeps the exports it replaced).
- **Interrupted runs** (the app stopped mid-run) are listed as such and can still be undone; their changes are worked out before any new run touches the folder.
- **Delete** a run's record from the panel.

### Faster and steadier
- **Thumbnails are cached on disk** (`~/.cache/photoshell/thumbs/`, 2 GB cap) and revalidated with ETags, and metadata reads go through a small pool of long-running exiftool processes.
- **Logs are sent as lines**, not re-sent whole every second.
- **Every step shows progress** now, including Geo Rename, Sync, Contact Sheet, Consistency, Stock Compliance and Catalog.

### Scripts
- Dry runs print `@@plan` lines and renaming scripts `@@rename` lines (only for the web UI); the command line is unchanged.
- `--files-from` for GPS Gap Fill (only listed photos are tagged), Geo Rename and GoPro Rename.
- Blur and Sync handle file names with line breaks again; scripts find their helper without `readlink -f`, so macOS shows the install hint instead of an error; Search and Catalog check the environment too.
- File lists ignore a UTF-8 byte-order mark and duplicate lines; `--types` needs at least one type; the geocode cache forgets "no address" answers after 180 days and handles backslashes.
- Annotate's dry run ends "planned=N".

## 1.8.0 — 2026-12-22

The scripts now share one helper and behave the same way, which prepares the web UI for previews and running on selected photos.

### Upgrading from 1.7.1
- **`-n` now means `--dry-run` in every script.** In Annotate, Contact Sheet and Search it used to mean "don't include subfolders"; use `--no-recursive` for that. A leftover `-n` now gives you a dry run, which writes nothing.
- **Photo Summary run with no arguments** now summarises the JPEGs in the current folder instead of printing its usage.
- **macOS needs Homebrew bash and GNU coreutils** (`brew install bash coreutils gawk`). The scripts check at startup and print this line if they are missing.

### Same options everywhere
- A folder argument, `-r/--recursive`, `--no-recursive`, `-t/--types`, `-n/--dry-run` and `--files-from FILE` work the same way across the photo scripts (see "Script conventions" in the README).
- **Dry run where it was missing:** Annotate (no model calls, no Ollama needed), Photo Summary (prints each summary), GoPro Rename (prints the new names), Contact Sheet (prints the planned sheets), and Search with `--copy-to` (lists the copies). GPS Gap Fill accepts `-n` anywhere on the command line.
- **Run on a list of files** with `--files-from`, on every script that changes photos plus Blur, Contact Sheet and Stock Compliance. Missing entries count as failures.
- **Folder argument** for Geo Rename, GoPro Rename and GPS Gap Fill, which used to work only in the current folder. Photo Summary takes folders and files.
- **Exit status 3** ("finished, but some files failed") from every photo script, shown in yellow in the UI.

### Web UI
- **Live progress:** the running step shows `Step · 12/340` on the pipeline strip, with the current file as a tooltip.
- **Photo Summary runs once per folder** instead of once per photo.
- **Help window images load** again.

### Reliability
- **Geocod.io lookups are cached** in `~/.cache/photoshell/`, so photos within about 11 m of each other share one lookup and re-runs cost nothing.
- **Scrub** counts an unreadable file and carries on instead of stopping the whole run.
- **Catalog** names files it cannot read and cleans up its temporary files.
- **Sync** keeps the export's file permissions.
- **A `/` in a location** (e.g. "Lewes/Rehoboth") no longer stops Annotate attaching the photo for the model.
- **Cancel** relies on the step's own watchdog instead of a blind kill timer.

### Development
- `scripts/lib/common.sh` is the shared helper (environment check, options, discovery, counters, progress, UTF-8 IPTC writes, cached geocoding).
- GitHub Actions runs the test suite and `shellcheck -S warning` on every push; all scripts are shellcheck-clean.

## 1.7.1 — 2026-12-21

Safety and correctness release. Nothing new to learn; several steps stop writing wrong data.

### Upgrading from 1.7.0
- The web UI now listens on `127.0.0.1` only. If you open it from another computer, or through the WSL IP address instead of `localhost`, start it with `--host 0.0.0.0`
- **Annotate - Description** now skips photos that already have a caption. Tick **Overwrite existing descriptions** to replace them; presets saved with 1.7.0 do not have this option set
- **Undo** is hidden for now (see below); use **Backup** before large edits
- Photo summaries without a location now end in "Unknown Location" instead of "Mystery Town, USA"

### Data safety
- **Annotate** now sends RAW, HEIC and TIFF files to the model as their embedded JPEG preview. Before, the model only received the file path for anything but JPG/PNG/WebP (and for any path containing a space) and invented a caption. Existing captions are kept unless you tick **Overwrite existing descriptions** (`--overwrite`)
- **Extract Photo Summary** writes readable values (`1/210 | 49.4 mm | WB: Auto | Metering: Multi-segment | Flash: No Flash`) instead of raw numbers, keeps the camera's capture time instead of shifting it into the computer's time zone, and no longer calls Geocod.io for photos without GPS or without a key
- **Sync EXIF & Rename** builds the synced file separately and swaps it in only on success, so a failed copy can no longer leave an export with no metadata. Synced exports keep their orientation (it used to be deleted) and their ICC colour profile, so Adobe RGB and other wide-gamut exports keep their colours
- **IPTC text is written as UTF-8** by every script, so Cyrillic and other non-Latin captions, keywords and names no longer turn into `?`. Existing Latin-1 text (for example the `©` written by 1.7.0's Copyright step) is converted first, so it stays readable
- **Metadata Replace** replaces keywords instead of appending: replacing `sunset` in `beach, sunset` used to give `beach, sunset, beach, dusk`
- **Set GPS Location** handles names like "Martha's Vineyard", and its XMP fallback keeps the hemisphere (it wrote western and southern coordinates as positive)
- **Geo Rename / GoPro Rename** leave a file untouched when the Geocod.io request fails, instead of renaming it to `mystery_town`. Photos without GPS still get `mystery_town` or your `--location`
- **Detect Blurry Photos** scores a reduced-size copy under memory limits and picks its worker count from free memory. ImageMagick also runs one thread per worker now (it used about 880 MB per worker on a 30-core machine). With one worker per core it could exhaust RAM on 24–45 MP files; every photo then scored `0000` and the "sharpest" picks were random. Unreadable files are reported instead of scored 0
- **Catalog** keeps the readable files of a batch when one file is unreadable (an empty file used to drop all 50)
- **Undo is hidden** until per-run metadata snapshots exist: the scripts no longer leave exiftool backups, and restoring old ones would discard newer edits

### Runs
- **Cancel** stops the whole run, including multi-folder project runs (it used to move on to the next folder) and every child process
- A step is stopped after 30 minutes **without output** (`PHOTOSHELL_STEP_IDLE_TIMEOUT`), not after 30 minutes in total, so long annotation runs finish
- Steps that finish with some failed files now show in **yellow with a warning icon**, the run ends "Completed with warnings", and you hear the attention tone instead of the success chime; scripts exit with code `3` in that case
- A step ends when its own process exits, even if something it started keeps running in the background

### Security
- The web UI listens on `127.0.0.1` by default (`--host 0.0.0.0` to share it on a network, with a warning), rejects requests for unknown host names, and only enables the Werkzeug debugger with `--debug`
- Undo, catalog and backup actions need the exact folder path; a typo can no longer act on a similarly named folder
- Blocked argument injection into exiftool through file paths and structured-search field names, and shell injection through the project-folder config editor

### Interface
- The **map** works again, using OpenStreetMap tiles darkened to fit the theme (CARTO's dark tiles now require an API key). Set `PHOTOSHELL_TILE_URL` to use another tile server
- All libraries and fonts are bundled, so the UI works offline; pages no longer re-download the app's JS and CSS on every load
- Thumbnails no longer lose their summaries when a photo has a numeric keyword such as a year
- The RAW-file advisory explains preview-based annotation instead of warning about hallucinations

## 1.7.0 — 2026-03-27

### Batch Metadata Editing
- **Metadata Replace** — find and replace text across 20 EXIF/IPTC/XMP fields with keyword-aware handling, regex support, case-insensitive matching, and dry-run preview
- **Copyright / Creator** — batch-write photographer name, copyright notice (`%Y` for year), email, website, credit, and source to IPTC/EXIF/XMP fields. Fills empty fields by default
- **Consistency Audit** — Ollama-powered analysis of descriptions across a photo set to detect outliers (wrong event names, location mismatches, tone drift). Four built-in prompts: general, event/location focus, tone/style, and hallucination detection
- Field discovery button for Metadata Replace samples photos and shows which fields have data with counts
- All three scripts use `-overwrite_original` (no leftover backup files)

### Quick Backup
- New Backup button near Target Folder creates a non-compressed `.tar` archive with optional recursive mode

### XMP Field Support
- Metadata Replace now covers XMP-dc (Description, Title, Subject, Rights, Creator) and XMP-iptcCore (AltTextAccessibility, Location, CreatorWorkEmail, CreatorWorkURL) — 20 searchable fields total

### Update Catalog Workflow Step
- New "Update Catalog" pipeline step keeps the SQLite catalog in sync with the folder
- Auto-creates if missing, prunes deleted files, indexes new files — all in one step
- "Rebuild from scratch" option for a clean recreation
- Positioned late in the pipeline so all metadata enrichment happens before indexing

### AI Search
- New **AI Search** tab in the Search panel — describe what you're looking for in plain language and Ollama generates search keywords and synonyms, then SQL matches them against your catalog metadata (descriptions, captions, headlines, keywords, locations)
- Two-phase architecture: one Ollama call for keyword generation, then instant SQL scoring across all text fields — fast and reliable with any catalog size
- Four search modes: General, Mood/Atmosphere, Subject/Activity, and Location/Setting
- Results ranked by keyword match count with a 1-10 relevance score, plus metadata snippets under each thumbnail
- Requires an existing catalog and running Ollama server — uses text models (not vision) for speed

### Sidebar Step Groups
- Workflow steps in the sidebar are now organized into 5 logical groups: Ingest & Prepare, AI Annotate & Audit, Organize & Cull, Edit Metadata, and Finalize
- Each group has a thin rounded outline and section label matching the design system
- Consistency Audit moved into the AI Annotate & Audit group (alongside Description, Keywords, Headline)

### Catalog Schema Expansion
- `catalog_build.sh` now indexes `ImageDescription` and `UserComment` fields alongside existing IPTC fields — rebuild your catalog to pick up the new columns
- Catalog quick search and structured filters now cover all text fields including Description and Comment
- All catalog queries detect available columns dynamically so older catalogs continue to work without rebuilding

### Stock Compliance Checker
- New **Stock Compliance** workflow step validates photos against 9 stock agency submission rules (Shutterstock, Adobe Stock, Getty, iStock, Alamy, 500px, Dreamstime, Depositphotos, 123RF)
- Checks file size, dimensions (megapixels), format, color space, title length/content, and keyword count per agency
- Results saved as JSON and displayed as red (fail) / yellow (warn) tags on thumbnails — click any tag for a per-agency breakdown modal
- Agency rules stored in an editable `stock_compliance.json` spec file
- UI panel with checkboxes for each agency (top 5 checked by default)

### Author Profiles
- Save and load photographer identity as named profiles in the Copyright/Creator step
- Dropdown shows profile name, email, and website for quick identification
- Selecting a profile auto-fills all 6 form fields (author, copyright, email, website, credit, source)
- Auto-fill copyright field (`© %Y <name>`) when author name is entered

### Create Project Folders
- New first step in "Ingest & Prepare" wraps `photofolders.sh` with a visual equipment category editor
- Add, remove, and customize equipment categories and their subfolder templates directly in the UI
- Load/Save config files for reuse across projects
- Mutually exclusive with all other workflow steps (grays out the rest when enabled)

### Backup Improvements
- Compression selector: none (default), pigz (parallel `-0` store), gzip, or auto-detect
- Cancel button kills the backup process and removes the incomplete archive file
- pigz uses `-0` (store mode) by default since photo files barely compress

### EXIF / IPTC Field Ownership
- Clear separation between technical and AI metadata: photo summary writes to `EXIF:ImageDescription` + `EXIF:UserComment` only. AI description writes to `IPTC:Caption-Abstract` only. AI headline writes to `IPTC:Headline`. AI keywords write to `IPTC:Keywords`. No more cross-writes between content types
- Thumbnail views (primary, catalog, search) auto-pick the photo summary from whichever EXIF field has the most pipe-separated segments via a shared `_bestSummary()` helper
- Without a catalog, thumbnails fall back to reading EXIF directly via `/api/search_meta` so the summary appears even before indexing

### EXIF Write Resilience
- All metadata-writing scripts now handle multi-segment EXIF files (common in Nikon Z exports) by falling back to IPTC+XMP when EXIF writes fail
- Affects: `extract_photo_summary.sh`, `annotate_photos_with_ollama.sh` (description, keywords, headline), `gps_gap_fill.sh`, `gps_set_location.sh`

### Geo Rename Resilience
- `geo_rename_photos.sh` now falls back to `ModifyDate` when `DateTimeOriginal` and `CreateDate` are missing — fixes skipped files from image editors that strip original dates

### Environment & Advisory Checks
- `GEOCODIO_API_KEY` is checked on page load — steps requiring it (Set GPS Location, Extract Photo Summary, Geo Rename, GoPro Rename) are grayed out with a tooltip if the key is not set
- RAW file advisory: warns when AI annotation steps target a folder containing RAW formats that vision models cannot process correctly

### Thumbnail Enhancements
- Folder browser thumbnails now show filename + camera summary (model · date · focal · aperture · ISO) when a catalog exists
- Filenames and summaries wrap instead of truncating — readable even with long geo-renamed names
- Hovering over a thumbnail shows caption or headline (not bare filename) when catalog data exists
- Thumbnail always shows filename regardless of catalog availability
- Photo preview modal now fetches and displays headline, description, caption, summary, and keywords
- Thumbnail grid size matches catalog search results (180px)

## 1.6.0 — 2026-03-25

### Set GPS Location
- New `gps_set_location.sh` geocodes a place name via Geocod.io and writes GPS coordinates to every matching photo
- Randomized spread: distribute coordinates naturally within a radius — choose miles, km, yards, or meters
- Skips files that already have GPS by default, `--force` to overwrite
- Recursive scanning with file type filtering
- New "Set GPS Location" workflow step in the UI with location input, spread radius + unit, and force overwrite toggle

## 1.5.0 — 2026-03-23

### Photo Catalog
- New `catalog_build.sh` script indexes EXIF/IPTC metadata from large photo collections into SQLite for instant searching
- Supports file type filtering, directory depth limits, filename and folder name glob patterns, and parallel exiftool workers with configurable batch size
- Four modes: build (full scan), update (incremental — only new files), prune (remove entries for deleted files), stats (show catalog summary)
- New "Catalog" tab in the Search panel with build/update/prune/remove buttons, collapsible build options, and a real-time progress bar
- Structured search with Discover Fields: numeric ranges, date pickers, camera model/file type checkboxes, keyword and caption search — same layout as the Structured search tab
- Free-text quick search across all indexed fields (filename, camera, lens, keywords, caption, location)
- Detects existing subcatalogs in subdirectories before building and lets you skip them to avoid duplicates
- Clickable search result thumbnails open the full preview modal with metadata footer

### EXIF/IPTC Viewer
- Photo preview modal now has EXIF and IPTC buttons that display the full metadata in a scrollable table
- Shows all fields returned by exiftool, sorted alphabetically with monospace field names

### Preview Modal Enhancements
- Rotate button rotates the image counterclockwise in 90° increments, auto-scaling to fit the container
- Download button serves the original full-resolution file
- Title shows filename, full path displayed in quotes below the image
- Catalog search result thumbnails load eagerly with 3-page ahead prefetch

### Search Improvements
- Text search launches with Enter key from the query field
- Elapsed time indicator on the Search button during text search ("Searching... 12s")
- Structured and text search results now render inline within their own tab panes

## 1.4.0 — 2026-03-22

### Annotate Headline
- New `--headline` workflow generates short headlines via Ollama and writes them to the IPTC Headline metadata field
- Three built-in prompts: newspaper caption style (8 words max), and two Adobe Stock-optimized title prompts (natural phrases under 70 characters, focused on subject, setting, and mood)
- Skips files where the headline is already populated — same safe-write pattern as keywords

### Blur Detection Performance
- Blur detection runs 4-8x faster with parallel scoring via `xargs -P $(nproc)`
- Batch exiftool replaces per-file `identify` calls for date extraction (~50x faster)
- Pre-generated thumbnail cache in `/dev/shm` for visual delta comparison
- New `-j/--jobs` flag to control parallel worker count
- Blur detection now supports 18 image formats including RAW (DNG, NEF, CR2, ARW, etc.)

### Security
- Fixed all 29 CodeQL path injection and command line injection alerts with `_sanitize_dir_path()` and `_sanitize_path()` on all new endpoints

### UI Improvements
- Clicking a sidebar workflow step again closes its configuration panel
- Clicking outside the inspector panel closes it
- New "Reset" button resets all workflow settings to defaults
- Blur comparison slider now loads full-resolution images (2400px) instead of tiny previews
- Scene navigation uses a dropdown + prev/next arrows instead of overflowing button rows

## 1.3.0 — 2026-03-22

### Photo Browsing
- Photo thumbnail grid with lazy loading via IntersectionObserver and "Load more" pagination — browse your photos visually after selecting a folder
- Click any thumbnail to open a full-size preview modal with filename
- Content view tabs let you switch between Thumbnails, Map, and Blur Comparison views

### GPS Map
- Interactive Leaflet.js map with clustered markers — see where your photos were taken at a glance
- Markers colored by camera model so you can see which device shot what
- Click any marker for a popup with thumbnail, filename, date, and camera info
- CartoDB Dark Matter tiles match the DaVinci Resolve dark theme (vendored for offline use)
- GPS coverage banner shows "N of M photos have GPS coordinates"

### Blur Comparison
- Before/after slider comparing the blurriest and sharpest photos from each scene — drag the handle to reveal the difference
- Scene navigation buttons when blur detection found multiple scenes
- Filmstrip with blur score badges on each thumbnail — click any to compare against the sharpest

### Streaming Logs
- Offset-based log polling sends only new content instead of the entire log on each poll
- Line numbers on every log line with step headers highlighted in accent color
- Scroll lock indicator when you scroll up — click to resume auto-scroll

### Metadata Panel
- Camera model breakdown showing which cameras were used and how many photos each took
- Date range display (earliest to latest photo date)

### Workflow Presets
- Save your current workflow configuration as a named preset and reload it later
- Presets stored as JSON files in `.photoshell/presets/`, named with `[a-zA-Z0-9_-]`
- Sidebar dropdown to select, save, and delete presets

### Undo / Revert
- One-click undo restores metadata from exiftool `_original` backup files
- Undo button appears in the sidebar when backup files exist in the current folder
- Operations logged to `.photoshell/operations.jsonl`

### Multi-Folder Project Mode
- Select a parent folder and PhotoShell auto-detects subfolders containing photos
- Runs the full pipeline across all subfolders sequentially — skip failed folders and continue with the rest
- Per-folder status tracking in job log output

### Drag-and-Drop
- Drop a folder from your file manager onto the UI to set the photo directory
- Full-page overlay with dashed accent border appears while dragging

### Testing
- 24 new integration tests covering all Flask API endpoints (browse, validate, photos, presets, undo, blur, GPS, run, status, log)
- Total test count: 81 passing

## 1.2.0 — 2026-03-20

### Structured Search
- Search photos by EXIF/IPTC field values: numeric ranges (aperture, focal length, ISO, exposure), date ranges, camera model, lens model, file type, keywords, and captions
- Field discovery scans a sample of photos to detect available fields, value ranges, and camera models — with stratified sampling across file types and parallel exiftool for speed
- PCRE regex support for filename, caption, and keyword searches (e.g., `IMG_\d{4}`, space-separated keyword terms with all-must-match logic)
- Tabbed search UI: "Structured" tab for field-based queries, "Text Search" tab for the original grep-style search
- Paginated results (50 per page) with Previous/Next navigation — handles thousands of matches without overloading the browser
- Thumbnail prefetching: current page loads eagerly, next 3 pages preload in the background
- Cancel button for long-running searches with elapsed time indicator
- Auto-recursive: discovers photos in subfolders when the selected folder has none at the top level

### Performance
- Parallel exiftool: structured search splits files across multiple exiftool processes (up to 8 workers) for ~4-6x speedup on multi-core systems
- Parallel directory scanning: 8-thread BFS for recursive file listing
- Tiered thumbnail strategy: embedded JPEG for grid (fast), camera preview for modal (sharp), direct serve for small JPEGs

### Security
- Fixed all 20 CodeQL "Uncontrolled data used in path expression" alerts with path sanitization layer (`_sanitize_path`, `_sanitize_file_path`, `_sanitize_dir_path`)
- Fixed "Uncontrolled command line" alert: file paths passed via stdin (`-@ -`) instead of command line arguments
- Flask debug mode disabled on network interfaces (only enabled on localhost)
- Added PR template and Code of Conduct for GitHub Community Standards

### Bug Fixes
- Photo preview modal no longer flashes the previous image while loading — shows a spinner until the new image is ready
- Image cleared from memory when preview modal closes

## 1.1.0 — 2026-03-19

### Search & Discovery
- Search results now display as a thumbnail grid with photo preview modal — click any result to see a larger image with filename, caption, summary, and keywords
- Thumbnails generated in-memory via exiftool embedded JPEG extraction (no temp files)
- Metadata coverage panel now includes Keywords alongside GPS, Caption, and UserComment
- "Scan all" button lets you scan every file in the folder instead of just a sample

### Contact Sheet
- New `--max-per-sheet N` option splits large collections across numbered sheets (e.g., `proof_1.jpg`, `proof_2.jpg`) — UI auto-defaults to 60 for folders with 60+ photos
- Fixed crash on large TIFF files (HDR panoramas, multi-layer edits) with ImageMagick memory limits and first-layer-only reading
- Filename now renders in italic, caption text in normal style, with proper horizontal padding

### Keyboard Shortcuts
- `V` validates the workflow (tool check + advisory + step ordering)
- `?` opens an in-app help modal with full documentation and Mermaid pipeline flowchart
- Completion sounds: ascending chime on success, descending tone on failure

### Bug Fixes
- Fixed form data collection — step settings were silently ignored because config panels moved outside the `<form>` element when clicked in the sidebar
- Fixed step config panels destroyed when navigating between steps (now preserved across clicks)
- Fixed `gps_gap_fill.sh` returning exit code 1 when all photos already have GPS
- Fixed `sync_exif_and_rename.sh` corrupting paths when multiple originals match the same stem (null bytes can't be stored in bash variables)
- Fixed `search_exif_iptc.sh` missing matches due to binary data in exiftool output (`grep -a`)
- Fixed UTF-8 decode crash on Windows-1252 encoded metadata (smart quotes, accented characters)
- Fixed Windows path normalization for thumbnail and search endpoints on WSL
- Added cache-busting to static CSS/JS files to prevent stale browser cache

### Ollama Integration
- Preflight now verifies `ollama serve` is running (not just that the binary exists)
- Model dropdown auto-discovers installed models and flags vision-capable ones
- Prompt selector with preview, inline editing, and save-to-file

## 1.0.0 — 2026-03-19

First versioned release. PhotoShell has been in active development since February 2026 — this release marks the point where the toolkit is stable, documented, and has a web UI.

### Web UI
- New Flask-based web interface for workflow orchestration (`ui/flask/`)
- Sidebar + inspector layout with DaVinci Resolve-inspired dark aesthetic
- Configure and run all workflow steps from the browser
- Folder browser modal with drive bar, breadcrumb navigation, and path validation
- Pipeline visualization showing step progress in real-time
- Advisory pre-flight checks that warn about missing GPS, existing metadata, ordering issues
- Tool dependency preflight (verifies exiftool, ImageMagick, Ollama, curl, jq are installed)
- Ollama integration: auto-discovers installed models, flags vision-capable models, validates server health
- Prompt management: browse, preview, edit, and save prompts for annotation workflows
- EXIF/IPTC metadata search with folder browsing and validation on directory fields
- Backup with size estimation and disk space check
- Keyboard shortcuts: `R` (run), `Esc` (cancel), `/` (focus path)
- Mobile responsive layout (sidebar stacks on small viewports)
- CSRF protection, rate limiting, structured logging, script execution timeout

### Script Hardening
- Batched exiftool calls in `extract_photo_summary.sh` (20+ per file → 1) and `contact_sheet.sh` (8+ → 1)
- Fixed pipe-to-while subshell variable loss in `gopro_geo_rename.sh`
- Fixed null-terminated tar input in `backup_folder.sh`
- Added collision loop bound (max 1000) in `geo_rename_photos.sh`
- Added mktemp error checking in `detect_blurry_photos.sh`
- Added API key placeholder detection in `extract_photo_summary.sh`
- Cached exiftool reads in `annotate_photos_with_ollama.sh`
- Optimized donor search with early termination in `gps_gap_fill.sh`
- Built upfront originals index in `sync_exif_and_rename.sh` (find-per-file → hash map)

### Security
- Fixed command injection in extract summary step (replaced `bash -c` with `find -exec`)
- Fixed XSS in docs modal (`textContent` instead of `innerHTML` for user data)
- Added Origin/Referer CSRF validation on all state-changing requests
- Added per-IP rate limiting (120 req/min)
- Sanitized error messages returned to clients

### Infrastructure
- Extracted shared constants (`PHOTO_EXTENSIONS`, step labels, tool deps) to `constants.py`
- Added `DESIGN.md` as the project's design system source of truth
- Batched advisory checks exiftool calls (5 process spawns → 1)
- Added job TTL cleanup, script execution timeout, symlink detection in folder browser
