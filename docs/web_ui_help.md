# PhotoShell Web UI

The PhotoShell web interface lets you look through a shoot, pick photos, and run steps on exactly those — with a preview first and undo afterwards — from a browser, no command line needed.

![](../images/14kej7c98tnlup988xaxeaf1njo.jpg)

## Quick Start

1. Click the **folder button** in the header (or press `/`) and type, paste or browse to a folder of photos. Recent folders are listed there too.
2. Tick the **steps** to run in the left column; click a step to see its settings on the right.
3. Optionally **select photos** in the grid (click, Shift-click, Ctrl/Cmd-click). With nothing selected, steps act on the whole folder.
4. Click **Preview** to see what would change, or **Run** (`R`). The button says what will happen, e.g. "Run 2 steps on 3 photos".

## Layout

- **Header** — the open folder (click it for recent folders, the path box, browse and backup), how many photos it holds, GPS share and date range, the library catalog's state, a badge for checks and advisories, and **Settings** (gear).
- **Left: pipeline** — the steps (grouped as before) with **Run**, **Preview**, **Validate** and **Reset** always in view at the bottom.
- **Middle: photos** — the search bar, coverage chips, the Grid / Map / Blur views and the selection bar.
- **Right: inspector** — the clicked photo (preview, camera line, headline, caption, keywords, GPS) or the clicked step's settings. Collapse it with its button; the grid stays where it was.
- **Bottom: panel** — **Runs**, **Log** and **Preview** tabs. Closed until you run, preview or undo something; drag its top edge to resize. When a run ends while it's closed, a toast offers **Show**.

PhotoShell remembers the last folder, recent folders, the library, the view, the search and the panel layout between visits.

## Workflow Steps

Steps run in the order you enable them. **Validate** (`V`) flags orders that cause problems and offers the recommended order. Enable only the steps you need.

```mermaid
flowchart TD
    subgraph G1 [Ingest & Prepare]
        PF[Project Folders] --> A[Sync EXIF]
        A --> B[GPS Fill]
        B --> B2[Set GPS Loc]
        B2 --> C[Summary]
    end

    subgraph G2 [AI Annotate & Audit]
        D[Description] --> E[Keywords]
        E --> E2[Headline]
        E2 --> E3[Consistency]
    end

    subgraph G3 [Organize & Cull]
        H[Blur Detect] --> F[Geo Rename]
        F --> G[GoPro Rename]
    end

    subgraph G4 [Edit Metadata]
        H2[Meta Replace] --> H3[Copyright]
    end

    subgraph G5 [Finalize]
        H5[Catalog Update] --> I[Contact Sheet]
        I --> SC[Stock Check]
        SC --> J[Scrub]
    end

    G1 --> G2 --> G3 --> G4 --> G5
```

| Group | Step | What it does |
|-------|------|-------------|
| **Ingest & Prepare** | Create Project Folders | Creates a standardized folder hierarchy (originals + processed) for a new photo project based on equipment config |
| | Sync EXIF & Rename | Copies metadata from original RAW files to exported JPEGs |
| | GPS Gap Fill | Fills missing GPS coordinates from the nearest photo that has them |
| | Set GPS Location | Geocodes a place name and writes GPS coordinates (with optional spread radius) |
| | Extract Photo Summary | Writes a concise technical summary (camera, lens, ISO, location) to metadata |
| **AI Annotate & Audit** | Annotate - Description | Uses Ollama to generate a natural-language description of each photo |
| | Annotate - Keywords | Uses Ollama to generate searchable IPTC keywords for each photo |
| | Annotate - Headline | Uses Ollama to generate a short headline for IPTC Headline field |
| | Consistency Audit | Ollama-powered detection of outliers in descriptions (wrong names, locations, tone) |
| **Organize & Cull** | Detect Blurry Photos | Measures sharpness, groups photos into scenes, selects the sharpest per scene |
| | Geo Rename Photos | Renames files to `YYYYMMDD-HHMMSS-camera-location.ext` using GPS data |
| | GoPro Geo Rename | Same naming pattern for GoPro MP4 clips |
| **Edit Metadata** | Metadata Replace | Find and replace text across 20 EXIF/IPTC/XMP fields with keyword-aware handling |
| | Copyright / Creator | Batch-write photographer name, copyright, email, website, credit, source |
| **Finalize** | Update Catalog | Keeps the SQLite catalog in sync — creates, prunes, and indexes in one step |
| | Contact Sheet | Generates a proof sheet image with thumbnails and metadata captions |
| | Stock Compliance | Validates photos against stock agency submission rules (file size, dimensions, format, color space, metadata) |
| | Scrub Metadata | Clears selected EXIF/IPTC fields (destructive — use with care) |

## Pipeline builder

The left column shows the **pipeline**: the steps that will run, numbered, in the order they run.

- **+ Add step** lists every step by group, with what it does. A step you add goes in at its recommended place (ingest and prepare first, then AI annotation and auditing, organize and cull, metadata editing, and catalog/output steps last). Steps already in the pipeline are ticked; a step that can't be used here says why (e.g. Create Project Folders runs on its own; Geo steps need `GEOCODIO_API_KEY`).
- **Reorder** by dragging a row, with its ↑/↓ buttons, or with **Alt+↑/↓** on its name. **×** removes it. Clicking its name opens its settings on the right.
- **Order warnings:** PhotoShell still checks the order. If it's risky (e.g. Geo Rename before GPS Fill), the rows involved are marked and a warning above Run offers the suggested order or **Keep my order**.
- **Photos without GPS:** when the pipeline has a step that uses GPS (the three Annotate steps, Extract Photo Summary, Geo Rename, GoPro Geo Rename), no GPS step (GPS Gap Fill, Set GPS Location, Sync EXIF & Rename), and some of the photos the run covers have none, a note above Run says how many ("12 of 40 photos have no GPS"; with a selection, of the selected photos) and which steps will run without their place. The Annotate steps take a photo's place from the summary Extract Photo Summary writes, which comes from its GPS, or the **Location Fallback** when it has none; with a fallback typed in, the note says so. **Add GPS Gap Fill** adds the step at its place, **Show them** shows the photos without GPS, and **×** hides the note until the steps or the folder change. It never stops a run. A GPS step placed after a step that uses GPS gets an order warning instead.
- **Presets** save the pipeline with its order and settings; loading one restores both (an older preset without an order gets the recommended one).

## Ollama Integration

The **Annotate - Description**, **Annotate - Keywords**, **Annotate - Headline**, and **Consistency Audit** steps use [Ollama](https://ollama.com) to analyze photos with a local vision model. The three Annotate steps can use a cloud model instead (see Cloud AI models below).

- The **Model** dropdown auto-discovers installed Ollama models
- **Vision models** (those with image understanding) are shown first with a "recommended" label
- The preflight check verifies that `ollama serve` is running before execution
- **Prompts** can be browsed, previewed, edited temporarily, or saved to the prompts file
- **Send to the inbox (don't write the photos)** — on by default for the three Annotate steps: the model's text goes to the **Inbox** tab for you to approve, edit or discard (see below), and photos whose field is already filled are asked about too. Untick it to write the photos directly (then **Overwrite** decides about filled fields).

## Cloud AI models (Settings › AI)

The Annotate steps, AI search and **Rank with AI** can use cloud models — Anthropic's Claude, OpenAI's GPT, Google's Gemini — when you add a provider's API key. Your local Ollama models keep working as before.

- **Keys:** Settings › AI has a row per provider: paste the key, **Save**, then **Test** ("Works: 41 models"). A key is stored encrypted (`ai-keys.enc` in PhotoShell's data folder, with its key in `~/.config/photoshell/key`, readable only by you) and never comes back to the page, which shows its last four characters. A key in the environment works too (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`); a saved one wins. **Remove** deletes a saved key.
- **What's sent:** each photo as a JPEG at most 1,568 px on its long side, turned upright, **without its metadata** (no EXIF, no GPS); a RAW goes as its embedded preview, never the RAW itself. With it goes a short text: the shoot's folder, date and time of day, camera and lens, focal length, aperture, shutter, ISO, and the **place**: the photo summary's place, else its GPS through Geocod.io or the offline places (as Settings › Places says), else the Location Fallback. The model is told to use that place and never to guess one, and to use the camera details to understand the photo without quoting them.
- **Privacy:** Anthropic and OpenAI don't use API data to train their models. **On Google's free tier, Google may use what you send to improve its products**; on a paid tier it doesn't.
- **Annotate:** choose a cloud model in a step's **Model** menu (after your local models: Claude Haiku 5.5, Sonnet 5.6, Opus 5.6; GPT-5.4 nano, mini, GPT-5.5; Gemini 3.1 Flash-Lite, 3.8 Flash, 3.1 Pro). Under it: "About 482 photos · ≈ $0.20 with Claude Haiku 5.5 (estimate)". When Description, Keywords and Headline use the same cloud model, **each photo is sent once** for all three; four photos are asked at a time. Send to the inbox, Overwrite, prompts, copies, sidecars and Undo work as with a local model. The Log ends with what it cost: "Cloud: 482 photos asked, 1,266,696 tokens in, 144,600 out, ≈ $0.20". A cloud model doesn't need Ollama.
- **What it costs** (measured 2026-12-25, caption + keywords + headline in one request per photo): Claude Haiku 5.5 about $0.50 per 1,000 photos, Gemini 3.8 Flash about $1.30 (its price doubles on 2027-01-01), GPT-5.4 mini about $2.30. Prices are in `scripts/lib/cloud_models.json`.
- **AI search:** Settings › AI › **AI search uses** — the local model (default) or a cloud model. Only your typed query goes to it.
- **Rank with AI:** in the Cull's toolbar (the scene's 10 sharpest shots that aren't rejected; the rest are named as left out) or in the grid's selection bar with 2–10 photos selected. One request with every photo; the model scores each 1–10 on composition, light, subject & moment and technical quality (the Cull's measured sharpness goes with each photo when there is one), gives an overall score, a reason per photo and a summary of why #1 wins. The result shows a score table (shaded: lighter is higher), a card per photo in rank order with its score bars and reason, **Pick #1** (5 stars outside a library, as the Cull's Pick best; undoable) and **Open #1 in the viewer**. The last ranking of the same photos is kept beside them and shown when you open it again ("Ranked 2 h ago"). Settings › AI › **Rank with AI uses** chooses the model (default: the best model of a provider with a key). Different models can disagree: that's taste.

## Three critics (Ask the critics…)

A second opinion on a frame you keep: Claude, GPT and Gemini, as peers, each judge **one picture** of a shot **blind and independently**, for the uses you choose, and PhotoShell lays their answers side by side. It never changes a photo, a star, a pick or a file: the reviews are a read-only view, kept per shoot.

- **Where:** the viewer's side panel (**Critics**, for the shown shot), the grid's selection bar (**Ask the critics…**, 1–20 photos), the Cull's toolbar (**Ask the critics…**: the focused shot, or this scene's picks) and the Cull's **Critics** drawer under the focused shot.
- **Uses:** fine art or exhibition and commercial stock by default (the ones you ticked last time come back), plus advertising, editorial, travel, large print, wildlife, social feed, wallpaper, and a **brief** of your own (name, audience, placement, aspect ratio, must-haves; **New brief…**). Portfolio or sequence needs neighbouring frames and isn't available yet. Each critic judges every chosen use in one request, with one score per use; uses are never combined.
- **Picture:** the **camera preview** (what the Cull shows: the JPG, or the RAW's embedded preview) or the **finished edit** (the shot's export under the shoot's `processed/`, found by its capture time and camera, so renamed exports are found; else by Sync's name rule). A shot without one is judged on its camera preview and the panel says so; a RAW with only a thumbnail is skipped.
- **What's sent:** the picture (at most 1,568 px, upright, the whole frame, converted to sRGB, **without any metadata**), its pixel size, the uses and the brief, and the shared instructions. Never its name, stars, picks, caption, keywords, place, GPS, camera, dates, earlier reviews or the other critics' answers. You agree once (the dialog's checkbox; Settings › AI › Critics to change); every run names the providers and the number of pictures.
- **Cost and cap:** the dialog shows "3 critics × 5 shots = 15 requests · ≈ $0.90 · cap $5.00" before you ask (about $0.18 a shot for two uses with the default critics). A run never starts a request that would pass the cap (Settings, default $5.00): "stopped at the $5.00 cap: 11 of 15 requests made". The same picture, uses and critic asked again costs nothing: the answer is reused.
- **Reading the panel:** **Works best for:** the use with the highest median score. Per use: each critic's score (highest first), the **range**, and the flags: **⚑ split** (scores 3 or more apart; Settings), **⚑ framing** (one wants it tighter, another as is), **⚑ opposite reads** (one calls a part of the frame an asset, another a problem). Then the agreement ("two strong, one conditional"), the **strongest dissent** (quoted), and **one experiment** to try (**show crop** draws a critic's crop over the photo). Expand a critic for everything it said: where the eye goes, evidence, gain and cost, the unconventional choice it defends, what the preview can't establish. A critic that didn't answer shows "no answer (why)"; one reply is a single opinion.
- **Argue it out** (a flagged use, priced): each critic sees the others' answers, anonymised and shuffled, makes the strongest case for the opposing reading and names what would change its mind. Both rounds are kept. The dialog can also argue out every flagged use of a run, within the cap. If a critic didn't answer in round 2, **Argue it out** stays offered: only that critic is asked again.
- **Closing the dialog** while the critics answer leaves the run going (it's already paid for); the panels show the answers as they arrive. **Stop** ends it.
- **What came of it:** **Changed my pick**, **New edit**, **Another use**, **I disagree…** (with a note): your record of the trial, tallied for the shoot under the panel.
- **Settings › AI › Critics:** the model for each critic (default: Claude Opus 5.6, GPT-5.5, Gemini 3.1 Pro; a provider without a key is left out), the split threshold, the cap, consent, your briefs, and per use **what the critics look for**: your own texts in place of the brief's (empty: the brief's; **Reset to the default**). A changed text is a new question: the critics answer afresh.
- Reviews are kept in the shoot's `.photoshell/critics.json` (the folder holding `originals/` and `processed/`, else the photo's folder), one history per shot whether you open the original or its export.

## One frame I nearly missed (Nearly missed…)

An exercise against your own habits: each of your picks beside another frame from the same moment (or nearby), **blind** — the same size, sides at random, nothing saying which is yours. You choose which works better for a use, and why; then it's revealed, with the three critics' reviews of both.

- **Where:** the Cull's toolbar (**Nearly missed…**: the open folder's shoot) and the grid's selection bar (the selected picks only).
- **Your picks:** the frames with a finished edit (a full export under the shoot's `processed/`, found by capture time or by name), plus any with five stars or the P flag. A pick exported as a panorama or HDR merge (pano, hdr in its name) is left out: its other frames aren't alternatives.
- **The challenger:** from the pick's own camera, another take of the same moment first (frames seconds apart), else a frame within ten minutes; never a near-duplicate of the pick (by the Cull's look comparison and its similarity setting), never a clearly soft frame, a reject, or anything in `_rejects/` or `panoramas/`. Up to six such frames are shortlisted, and one inexpensive critic (Settings › AI › Critics › **Challenger chooser**; by default Claude Haiku, GPT mini or Gemini Flash, whichever has a key) picks the strongest for the use — it sees only the alternatives, never your pick. The Cull scores the shoot's frames it hasn't scored yet when the session starts (a minute or so for a few hundred).
- **A round:** both pictures as the camera shows them (the original's JPG — your finished edit is never shown, so it can't give the pick away), no names, no stars. Vote **A**, **About the same** or **B** (keys ← = →), with a one-line why if you like. The vote is final for the round.
- **The reveal:** which side was your pick, the other frame's name ("not exported", and how far apart they were taken), the chooser's reason, your vote, and the three critics' scores for both frames for the use, with their reasons; then **What came of it** (Changed my pick, New edit, Another use, I disagree…). The critics' reviews are kept as usual, so the viewer's Critics panel shows them too.
- **Rounds:** up to 10 at a time in random order (or every pick); picks you haven't played come first, and a pick played before gets a different challenger. **Stop** shows the tally: "You kept your pick 7 of 10 · chose the other frame 2 · about the same 1", and for the shoot overall.
- **Cost:** shown before you start (the chooser, about a cent a round; the critics for both frames, less when your pick was reviewed before); the critics' cap applies to the whole session, and nothing is spent on rounds you never reach.
- Nothing is written to your photos, stars or picks. Sessions are kept in the shoot's `.photoshell/nearly_missed.json`.

## Portfolio review (Portfolio review…)

Across several shoots, what you keep against what you shoot: a burst counted once, compared within each shoot, with every share given as a count; then up to 20 frames worth another look, and one field exercise. Nothing is written to your photos, stars or picks.

- **Where:** **Portfolio review…** in the header, when the open folder holds shoots (folders with `originals/` and `processed/`) or is a shoot. Earlier reviews of the folder are listed in the setup dialog and reopen.
- **Setup:** the shoots (all ticked), **Include frames moved to _rejects/** (off: they're normally left out), **Your usual use** (preset from where your exports went: most full exports with a copy under `processed/social/` → the social feed; under a stock folder → commercial stock; a print folder → large print; else fine art), the uses for the frames worth another look (the critics' uses), the cost and the cap.
- **Scoring first:** a burst needs the Cull's look and time, so frames the Cull hasn't scored are scored first (**Score them first**: free, it writes only the Cull's scores, with its progress); then the dialog shows the bursts and the cost. On a large library the bursts are counted in the background the first time after PhotoShell starts (it reads each frame's capture time: a few minutes); after that the dialog answers at once.
- **Bursts:** the Cull's scenes (frames seconds apart that look alike, by the Cull's gap and similarity settings), each counted once. A burst is **kept** when one of its frames is a pick (a finished edit, five stars or the P flag); the others are **not exported**.
- **What's measured:** for each burst, one frame (the kept one, else the sharpest): what a pixel can show, here and free — saturation, tonal range, crushed shadows, where the sharpness is — and what has to be seen, by one look from an inexpensive model (the challenger chooser: Claude Haiku, GPT mini or Gemini Flash) at 768 px, blind — horizon, subject size, a foreground anchor, the weather, people, empty space, symmetry. Each measurement is kept in the shoot's `.photoshell/traits.json` and never asked for again.
- **The pattern:** per trait, its share among the bursts shot and the kept ones, with counts ("61% (73/120)"), compared within each shoot (a garden visit and a fair don't skew each other). Shoots with nothing kept aren't measured (nothing is spent on them) and are listed as not compared. **⚑ disproportionately kept**: kept at least 1.5× as often as shot, in ten or more kept bursts, with up to three example pairs from the same shoot; **frequently shot, not especially kept** too. A folder named `portfolio` beside the shoots is a reference column (what the model sees only; the contact sheet left out). An archive cannot show what was never photographed.
- **Frames worth another look:** up to 40 not-exported frames (sharp enough, not a near-duplicate of a kept one; the ones furthest from your habits first) go to the three critics for the chosen uses; up to 20 are shown — a strong fit for another use, a credible minority favourite, or a stylistic departure — each with what your usual pick (the nearest kept frame) does better and what this one offers instead, from one critic (named on the card) seeing both without names. Click a frame to see it large (Escape closes it); **Why the critics liked it** shows each critic's score and reasons for that use.
- **A field exercise:** from the clearest habit, e.g. "Wide views with the horizon in the lower third are kept 1.6× as often as they're shot. Revisit Longwood Gardens and make a second composition of the same subject without the horizon. Keep the first version for comparison."
- **Cost:** shown before you start (measuring, a fraction of a cent a burst, and the frames worth another look); a cap per review (Settings › AI › Critics › **Cost cap per portfolio review**, default $15.00). The measuring holds back the critics' share; a review stopped at the cap is made from what was measured and says so. **Stop** keeps what's measured; the next review goes on from it. A second review of the same shoots costs nothing. One review runs at a time per folder: reopening the dialog while one runs shows its progress.
- Reviews are kept in the open folder's `.photoshell/portfolio_reviews.json`; the critics' answers are ordinary critics reviews (the viewer's Critics panel shows them).

## AI inbox

The **Inbox** tab in the bottom panel collects the suggestions for the photos the grid covers (the open folder and below, or the library in Library scope), with a count on the tab.

- One card per photo: its thumbnail and name, and per field what the photo has **now** and the **suggestion**, which you can edit. Keywords start as the photo's keywords plus the new ones (comma-separated). Tick the fields to write.
- **Approve** writes the ticked fields to the photo (IPTC and XMP) — and to its copies, the same-named versions under the shoot's `processed/` — as one edit you can undo in Runs. **Discard** drops the suggestions.
- **Approve all (N)** asks first, then writes every card's suggestions in **one run with one Undo**. A field whose value changed after it was suggested is marked **changed since** and left out.
- While an approval saves, the Inbox's toolbar says how far it has got ("Saving 40 photos and their copies: writing 12 of 80", with a bar) and stays in view as you scroll; the cards being saved are dimmed and can't be edited until they're done. A save waiting behind a run in the same folder says so. **Undo** in the "Approved" message shows there too ("Undoing the approval of 40 photos…") until it's done.
- The viewer shows a photo's pending suggestion under its field: **Use** (writes it) or **Dismiss**.
- A shoot-level Annotate run asks the model once per full export, not again for its copies; a selection is asked about exactly.
- Suggestions are kept beside the photos (`.photoshell/inbox.json` in each photo's folder) and follow renames. Undoing an approval puts the photo back; the suggestion doesn't come back.

## Checks and advisories

**Validate** (`V`) checks the tools (exiftool, ImageMagick, Ollama, curl, jq), the step order, and advisories (fields that would be overwritten, RAW files sent to a vision model…). Missing GPS is the note above Run (see Pipeline builder). Results appear behind the **badge** in the header (and open when there's a problem); advisories found when a folder opens show a toast. Step-order concerns stay in the left column above Run, with **Use suggested order** and **Keep my order**.

## Photos

The grid shows every photo in the folder **and in its subfolders** (each with its subfolder under the name). **This level only** shows just the folder's own photos. Hidden folders (`.photoshell`), Blur's output folders (`analyzed`, `scenes`, and `selected` beside `analyzed`) and the Cull's `_rejects` folders are never shown as photos (opening `_rejects` itself shows its photos).

**Reference originals.** In a shoot laid out by Create Project Folders, the camera files in `originals/` (beside `processed/`) are reference material: Sync reads their EXIF and names, and your exports in `processed/` are what you work on. So the shoot's `originals` folder is left out of the grid, the coverage counts, searches, the map, the inbox and whole-folder runs (also a step's own "Include subfolders"). **Show originals (N)** above the grid — shown when there are some — brings them back for the folder you have open; it switches off again when you open another folder. Opening `originals/` (or a folder inside it) shows its photos as usual.

Badges on each photo: picked, rejected (the photo is dimmed) or its stars, GPS, caption, keyword count, RAW, video, the Blur score (after Detect Blurry Photos) and stock-check results. Photos load as you scroll.

- **Click** a photo to select it and show it in the inspector; **double-click** (or **Open** in the inspector) opens the viewer.
- **Shift-click** selects a range, **Ctrl/Cmd-click** adds or removes one, **Ctrl/Cmd-A** selects every photo that matches (also ones not loaded yet), **Esc** clears the selection.
- From the keyboard: arrows move, **Space** opens the viewer, **Ctrl/Cmd+Space** selects or deselects the photo, **Enter** shows it in the inspector.
- Stars and flags, as in Lightroom: `0`–`5` set the stars of the selected photos, `X` rejects them, `P` picks them (photos in the library) and `U` clears the flags. Each press is one recorded run, so the Runs tab can undo it.
- The selection bar: **All**, **None**, **Invert** and **Copy selected to…** (makes copies in another folder; a name already there becomes "a (2).jpg", so nothing is overwritten).

Four views: **Grid**, **Map** (see below), **Cull** (see below) and **Blur** (before/after slider, after Detect Blurry Photos). The grid's keys (`0`–`5`, `X`, `P`, `U` on the selection) work in the Grid view only.

## Map

The map shows the photos the grid shows — the open folder and below, a search, or AI search results — at their GPS positions, clustered and coloured by camera; click a marker for its thumbnail, date and camera.

- **No GPS (N)**, beside the map, lists the photos without a position (a full export once, not its copies). **Drag** one onto the map to place it there. Click to select a photo (Ctrl/Cmd-click adds one) and drag one of the selected to place them all.
- **Drag a marker** to move that photo. **Click a cluster** to select its photos in the grid.
- **Place selected photos…** (keyboard friendly): with photos selected, click it, then click the point on the map — or press **Enter** to use the centre crosshair; **Esc** cancels.
- Each placement is one edit: GPS is written to EXIF (with N/S/E/W) — or to XMP where a file's EXIF can't be written — rounded to 6 decimals. A full export's copies get the same position in the same run. It waits behind a run in the folder ("Waiting for the run in this folder to finish…"), then says "Placed N photos · Undo"; the Runs tab lists it.

## Cull

The **Cull** tab is for the first pass right after a card dump, before Lightroom sees the shoot: go through the shots scene by scene, keep the sharp ones, reject the rest, then move the rejects out of the shoot. Open the folder to cull (the camera's `photos` folder, or the shoot with **Show originals** ticked) and click **Cull**; **Open for culling** in the ingest dialog opens it there. Opened on a camera's `raw/` or `jpg/` folder, the Cull works on the `photos` folder holding both ("Cull of photos/ (raw and jpg together)"), so a shot never loses its other file.

- **Shots.** A RAW and its JPG (or HEIC) with the same name, in the same folder or in `raw/` (or `dng/`) and `jpg/` side by side, are one shot, shown from the JPG; any other file of that name there (a DNG made from the NEF, a TIFF) belongs to it too. Everything you do to a shot applies to all its files (and the RAW's sidecar). Lightroom's `-Edit.tif` and `-HDR.dng` files are shots of their own. Videos are left out.
- **Preparing.** The first time a folder is culled, its shots are scored: "Preparing the cull: 212 of 352 shots", with **Cancel** (what's scored is kept; **Score them** goes on later). Shots that couldn't be read (a file locked for a moment) are listed with **Try again**. About 2.5 s per 30 Z9 frames. The scores live in the folder's `.photoshell/cull.json`, so a reopened folder is instant; a shot keeps its scores while it's the same photo (writing stars or a caption doesn't redo it) and is scored again when another photo takes its name. See <a href="#" class="docs-internal-link" data-doc="cull_index">cull_index.md</a>.
- **Scenes.** Consecutive shots no more than **Gap** seconds apart (5 by default) that also look alike (**Similarity**: how many of the 64 bits of their fingerprints may differ, 10 by default) are one scene. **Group: by similarity** shows near-duplicate groups across the whole folder instead, whenever they were taken. The sliders regroup at once. A shot without a capture time is a scene of its own.
- **Best.** The sharpest shot of each scene that isn't rejected carries **★ best**. It's a suggestion: nothing is written until you pick it. The sharpness (0–1) compares shots of one scene; it isn't the Blur step's score.
- **The strip and the shot.** The scene's shots run across the top with their sharpness, the best mark, stars, a flag when picked and ✕ (dimmed) when rejected; the header says "Scene 12 of 61 · 14:02:31 · 6 shots · 1 picked · 2 rejected". Below, the focused shot large, with its sharpness, stars, pick and time. In "by time", **≈ N elsewhere** says a shot has near-duplicates in other scenes and jumps to the first.
- **Keys** (when no field has the focus):

  | Key | Action |
  |-----|--------|
  | `←` / `→` | Previous / next shot in the scene |
  | `↑` / `↓` | Previous / next scene (to its best shot) |
  | `Home` / `End` | First / last scene |
  | `0`–`5`, `X`, `P`, `U` | Stars, reject, pick, clear the flags, on both files of the shot |
  | `Shift+X` | Reject every shot of the scene except the picked ones (or the best one) |
  | `Space` | Open the viewer on the shot |
  | `Z` | A 100% crop at the focus point (the camera's AF point when the file records it, as Nikon's do; else the most detailed part); `Z` again closes it |

  Each key is an edit through the same queue as the grid's: the strip shows it at once, it's saved as a run (waiting behind a run in the folder), and a failed save puts the shot back as it was. Picks need the library catalog.
- **Pick suggested best (N)** picks every scene's best shot not yet picked, in one run. Without a library catalog it gives them 5 stars instead, and says so.
- **Move N rejects…** asks first ("Move 5 rejected shots (10 files) to …/_rejects/? You can undo it in Runs."), then moves every rejected shot to `<shoot>/_rejects/<the same path>`: NEF, JPG and sidecar together, or, if any of them can't be moved (a name already taken in `_rejects/`, a read-only folder), none of them. It's one run, recorded at the shoot and listed in the culled folder's Runs; **Undo** there (or in the toast) moves everything back. `_rejects/` is outside `originals/`, so a Lightroom import of `originals/` doesn't pick the rejects up, and PhotoShell leaves it out of the grid, searches, the map, the inbox and whole-folder runs. PhotoShell never deletes it. See <a href="#" class="docs-internal-link" data-doc="move_rejects">move_rejects.md</a>.
- **Similar.** Where a folder (or one above it) has been prepared for the cull, the viewer lists a photo's near-duplicates under **Similar (N)**, as close as the Cull's **Similarity** setting; click one to open it.

## Coverage chips

Under the search bar: **GPS 13/21 · Caption 0/21 · Keywords 2/21 · Headline 0/21**, with the date range and cameras, counted over the folder and everything below it (or over the library in Library scope).

- Click a chip to show the photos **without** that field (it adds `!gps`, `!caption`… to the search).
- **▸ Fill GPS / ▸ Annotate** next to a chip ticks the step that fills it in, selects the photos without it and opens the step's settings — ready for Preview or Run.

## Search

One search bar, with a switch: **This folder** (the open folder and below) or **Library** (every shoot, from the library catalog). Results fill the grid; in Library results each photo shows its folder as a link that opens it.

Limit by folder name with `in:` — usually you search across shoots but narrow by the folder: `in:2025 fountain`, `in:"Longwood Gardens" sunrise`. Several `in:` terms must all appear in the photo's folder path (below the library); case doesn't matter and `%`, `_` and other characters are taken literally. Typing `in:` suggests folder names; `camera:` and `lens:` suggest values seen.

| Search for | Type | Finds photos… |
|---|---|---|
| Words | `sunrise`, `"golden hour"` | with the words in the file name, caption, headline, keywords, description, place, camera or lens |
| Folder | `in:2025`, `in:"Longwood Gardens"` | whose folder path contains the text |
| Field text | `camera:X-T3`, `lens:16-55`, `kw:sunset`, `caption:barn`, `headline:`, `description:`, `place:Lewes`, `file:DSC_` | whose field contains the text |
| Numbers | `iso:>3200`, `iso:<=800`, `f:2.8..5.6`, `focal:35` | in the range (`>`, `>=`, `<`, `<=`, `=` or `a..b`) |
| Dates | `date:2025-06`, `date:2025-06-01..2025-06-09`, `date:>=2025-01` | taken on that day, month or year, or in the range |
| Has / missing | `has:gps`, `!caption` | with / without GPS, a caption, keywords, a headline or a description |
| Media | `type:video`, `type:photo` | of that type (videos show a video badge) |
| Any field | `tag:EXIF:LensModel=XF16-55`, `tag:Headline~^Sun` | whose field equals the value, or matches the regular expression after `~` |
| EXIF or IPTC only | `exif:fujifilm`, `iptc:wedding` | with the words in the EXIF (camera, lens, description, comment) or IPTC (headline, caption, keywords, copyright, credit, source, place) fields only |
| Pattern | `/^DSC_\d+/` | whose text matches the regular expression |

Each term shows as a chip under the bar; **×** removes it. Unknown fields are reported under the bar and searched as plain words.

**This folder** uses the library catalog when the folder is inside the library and indexed, and otherwise reads the photos directly (slower on big folders). **Library** needs the catalog: "Build…" opens Settings. In Library scope, `tag:` works only for fields the catalog has; other tags are noted and ignored.

**✨** searches with AI (Ollama): describe what you're looking for in the search box, pick the search mode and model in the ✨ menu, and a local model turns it into keywords and synonyms that are matched against the catalog — within the same scope and `in:` limits. Needs the catalog and `ollama serve`.

## Library and catalog (Settings)

Set the **library folder** once in **Settings** (gear) — the folder that holds all your shoots. Its catalog (`<library>/.photoshell/catalog.db`) makes Library search instant.

- **Build** indexes every photo; **Update** re-indexes new and changed photos and drops deleted ones; **Prune** drops entries for missing files; **Remove** deletes the catalog. Build options limit file types, depth and name patterns.
- It stays fresh by itself: opening a folder inside the library updates that folder's entries in the background (the header shows "updating…"), and every run updates the folders it changed.
- Catalog work never blocks Run, Preview or Undo.

## Preview

**Preview** shows what the ticked steps would change without changing anything: for each step, each photo's field as it is *now* and what it *would become*, and any renames. It covers the same photos Run would (the selection, if any). AI steps show "written by the model" (no model is called); Consistency Audit can't be previewed (it needs the model). Untick photos to leave them out, then click **Apply to N photos** to run the same steps on the ticked photos only. Later steps are previewed against the photos as they are now, not as earlier steps would leave them.

## Runs and Undo

The **Runs** tab of the bottom panel lists every run for the open folder (for a folder with subfolders, also their runs); in Library scope, the library's runs. It survives reloads; a run still working after a reload is picked up again.

- **Log** shows the run's saved log; **Changes** shows photo, field, before and after, and renames.
- **Undo** puts back every field the run changed and reverses its renames. Anything changed again since (by hand or by another run) is left as it is and listed as skipped. An undo can itself be undone.
- **Delete** removes a run's record; it can't be undone after that.

Undo doesn't delete files a run created (contact sheets, Blur's folders, backups), and it can't bring back embedded data a step deletes outright (an embedded thumbnail or camera maker notes removed by Scrub with `all`); Changes and the undo log say so when that happens. Records live in the photo folder's hidden `.photoshell/runs/` folder for 90 days (at most 50 per folder). Only one run, preview or undo can work on a folder at a time.

## Runs across subfolders and shoots

- **Selected photos in one folder:** the steps run on those photos, in that folder.
- **Selected photos in several folders** (subfolders, or shoots in Library results): the steps run folder by folder, each folder getting its own record (undoable on its own) under one project run. The folder holding them all (the open folder, or the library) is locked while it runs.
- **Nothing selected:** the steps run on every folder that holds photos at or below the open folder (with **This level only**, just the folder itself).
- **Create Project Folders**, **Contact Sheet** and **Update Catalog** are about the folder as a whole: in a run across folders they run once on the open folder (Create first, the others last), and the contact sheet covers all of it.
- Steps that don't take a list of photos (Detect Blurry Photos, Consistency Audit, Contact Sheet, Stock Compliance) look at whole folders even when photos are selected. Consistency Audit with its fix option changes photos, so with a selection it asks first.
- A step's own "include subfolders" option is switched off in a run across folders (each folder is already its own run).
- If selected photos have gone (renamed or moved by a run), Run says so and updates the selection instead of running on something else.

## Workflow Presets

Save your current pipeline and its settings as a named preset for reuse:

- **Save** — click the floppy icon next to the preset dropdown, enter a name (the pipeline's order is saved too)
- **Load** — select a preset from the dropdown: its steps, in its order, and all their settings; a step that isn't available here is left out, with a message
- **Delete** — click the trash icon to remove the selected preset

Presets are stored as JSON files in `.photoshell/presets/`.

## Viewer

**Space** on a photo (or a double-click, or **Open** in the inspector) opens the viewer: the photo full size, with its file name, folder and camera line.

- **←/→** step through the grid's photos (further pages load as you go; missing photos are skipped); **Home/End** jump; **Esc** returns to the grid, on that photo.
- **Rotate** turns the view only (the file isn't changed); **Download** fetches the original.
- **Every tag**, grouped as Camera, Exposure, GPS, IPTC, XMP, File and Other. Type in the filter box (e.g. `iso`) to show only the matching rows; Esc clears it.
- **Edit in place:** headline, caption and keywords (type a keyword and press Enter or a comma; × removes one). Enter or leaving the field saves; Esc reverts. Stars, reject and pick have buttons too. The status line says "Saving…", "Saved · Undo", or "Waiting for the run in this folder…" while a run holds the folder (the edit is saved after it).
- **Ctrl/Cmd+Z** undoes the last change made in the viewer, then the one before.
- **AI suggestions** waiting in the inbox show under their field ("Suggested: … · Use · Dismiss").

Each field is written in its IPTC and XMP forms, so Lightroom and Bridge see the same values: headline (`IPTC:Headline`, `XMP-photoshop:Headline`), caption (`IPTC:Caption-Abstract`, `XMP-dc:Description`), keywords (`IPTC:Keywords`, `XMP-dc:Subject`) and stars (`XMP-xmp:Rating`). A file type that can't hold a field (WebP and GIF take XMP but not IPTC) is reported. See <a href="#" class="docs-internal-link" data-doc="edit_metadata">edit_metadata.md</a>.

## Ratings and picks

As in Lightroom: **`0`–`5`** set the stars, **`X`** rejects, **`P`** picks, **`U`** clears the flags (pick and reject exclude each other). The keys act on the photo in the viewer, or on the selected photos in the grid, where one press is one run for all of them.

- **Stars and reject** are written into the photo (`XMP:Rating`; −1 means rejected). For RAW files see [RAW files and sidecars](#raw-files-and-sidecars): Lightroom and Bridge read stars on proprietary RAW files from `.xmp` sidecars only.
- **Picks** have no standard XMP field, so PhotoShell keeps them in the library catalog (set the library in Settings). They follow renames and survive catalog updates and rebuilds.
- Tiles show a flag for picked photos, a red mark (and dimmed photo) for rejected ones, and ★N for stars. The **Rated** chip shows the photos with stars; search with `rating:>=3`, `has:rating`, `!rating`, `is:reject`, `is:pick`.
- Every change is a recorded run: the Runs tab folds consecutive edits into one **Edits · N photos** row, which opens to each edit with its own Undo.

## Ingest from card

**Ingest from card…** (in the folder menu) copies a camera card into a shoot:

1. **Card:** a drive letter (`D:\`) or a folder; the last one is remembered. Under WSL a drive letter is found wherever it's mounted (`/mnt/cdrom`, `/mnt/d`); if it isn't mounted, the dialog shows the command (`sudo mkdir -p /mnt/d && sudo mount -t drvfs D: /mnt/d`). PhotoShell only reads the card: nothing on it is ever changed (format it in the camera).
2. **Shoot:** a new shoot (date, by default the card's earliest capture date, and a name; it's made in the library folder as `YYYY-MM-DD Name` in Create Project Folders' layout) or an existing one (the library's shoots, newest first, or Browse).
3. **Preview** reads the card's EXIF and lists per camera the RAW, JPG and video files to copy, what the shoot already has, what stays on the card (e.g. `NIKON001.DSC`) and the free space. A camera the Create Project Folders config doesn't list asks where its files go (`photo_cameras/<model>` by default); the answer is remembered.
4. **Start** copies with progress, MB/s, the time left and **Cancel**. Each file goes to `originals/<category>/<camera>/photos/raw` (RAW), `photos/dng` (DNG, where the category has it), `photos/jpg` (JPG, HEIC, TIFF) or `videos/original`, is checked against the card (SHA-256) and only then gets its name. A shot the shoot already has (also when renamed or moved to `_rejects/` since) is skipped; a new shot whose name is taken gets `name (2).ext`, with the same number for both files of a NEF+JPG pair. Nothing is overwritten.
5. **Open for culling** opens the photos folder that got the most stills on the [Cull](#cull) tab; **Open the shoot** opens the shoot.

The ingest is listed in the shoot's Runs ("N copied · can't be undone": the card may be formatted since, and undoing would delete the only copies). Its record keeps a manifest of what was copied. On the command line: [`ingest_card.sh`](ingest_card.md).

## Places (Settings)

**Settings › Places** downloads the **offline places** (GeoNames, about 10 MB, CC BY 4.0): every town of 1,000 people or more. Then Geo Rename, Set GPS Location, Photo Summary and GoPro rename work without a Geocod.io key, without a network and outside the US and Canada:

- **Reverse** (Geo Rename, Photo Summary, GoPro): the nearest town within 25 km, as "City, State, Country" (`Lewes, DE, USA`). Used when there's no key, the request fails, or Geocod.io has no address.
- **Forward** (Set GPS Location): a name like "Zurich, Switzerland" or "Paris, France" goes to the offline places first (Geocod.io would answer with Zurich, KS); otherwise Geocod.io answers first. The step's log names the place found and where from.
- **Place names from:** "Geocod.io, offline places as a fallback" or "Offline places only". The geo steps say which source they'll use, and are off only when there's neither a key nor offline places.
- **Update** downloads them again; **Remove** deletes them. Offline answers aren't cached, so a key added later gets Geocod.io's precise address.

## Protect RAW originals

With **Settings › RAW edits › Protect RAW originals** on, nothing PhotoShell does changes a camera file's bytes: a proprietary RAW (NEF, CR3, ARW…) or a DNG stays exactly as shot. It is on for a new installation; an installation upgraded from 2.5 keeps its old behaviour until you turn it on (a notice at the top of the page offers it once).

- **Where an edit goes.** A RAW's edits (the viewer, the Inbox, and every step that writes metadata) go to its XMP sidecar: the one it has, or a new one, made from the RAW's own XMP, for a RAW PhotoShell ingested. A RAW from an older shoot without a sidecar is **refused** (Lightroom may already know it, and a new sidecar could reset its develop settings when Lightroom reads it); a DNG keeps its metadata inside and is refused too.
- **Refused before anything runs.** A run that would change a refused file doesn't start. A dialog names the files and offers **Allow sidecars for this shoot**, **Allow edits inside DNGs** (for a DNG's shoot), **Leave these out and run**, or **Cancel**. The shoots you allowed are listed under Settings › RAW edits, where each can be turned off again. A shoot is the folder holding `originals/` and `processed/` (else the photo's own folder); its switches live in `<shoot>/.photoshell/raw_policy.json`.
- **Clearing a value the RAW holds hides it.** PhotoShell can't remove a caption or a GPS position from the camera file, so it hides it: the viewer shows **Hidden in PhotoShell** ("Other apps reading the camera file may still see it") with **Restore**. Hidden fields are left out everywhere PhotoShell shows or uses the photo: badges, both searches, the catalog, the map, the AI's context, exports (Sync) and the steps' "already filled" checks. The markers live in `<folder>/.photoshell/hidden.json`, follow renames, and keep their meaning when protection is turned off.
- **Changed outside PhotoShell.** When another app (Lightroom) writes a value into the sidecar of a field you hid, the viewer says so, with **Keep hidden** and **Use the new value**.
- **Preview** shows where each change goes ("DSC_0001.NEF → DSC_0001.xmp"; a removal there is "hidden in PhotoShell") and lists the refused files.
- **Steps:** Copyright, Set GPS Location, GPS Gap Fill, Replace, the Annotate steps and Consistency write a RAW's sidecar (through a metadata-only copy of the RAW, never the RAW). A field a sidecar has no place for (EXIF `ImageDescription`, `UserComment`) is skipped with a line in the Log; Extract Photo Summary therefore skips protected camera files. **Scrub** refuses them (it must change the file itself): use **Copy without location** to share one. Geo Rename renames the RAW and its sidecar together and records the old name in the sidecar.
- **Undo** puts sidecars and markers back together; a marker changed since is left and reported. Undoing a run made before protection that wrote into camera files asks first ("This undo writes into N camera files changed before protection was on…"); redo asks the same.
- **Copy without location** (beside Copy selected to…) copies the selected photos (and a RAW's sidecar) without GPS or place names. Each copy is read back; one that still has a location field is named in a red notice.

## RAW files and sidecars

With Protect RAW originals off, stars, rejects, captions, headlines, keywords and GPS set in PhotoShell on a camera RAW file (NEF, NRW, CR2, CR3, ARW, ORF, RAF, RW2, PEF, SRW, X3F) go where Lightroom will find them:

1. **The RAW has an XMP sidecar** (`DSC_0001.xmp` beside `DSC_0001.NEF`, from Lightroom, Bridge or PhotoShell): the edit goes into the sidecar. Everything else in it is kept, Lightroom's develop settings included.
2. **The RAW came in through PhotoShell's Ingest from card**: a new sidecar is made, starting from the RAW's own XMP, and the edit goes there.
3. **Any other RAW** (an older shoot Lightroom may already have): the edit goes inside the file, as before. A new sidecar without Lightroom's develop settings could reset them on "Read Metadata from Files".

JPG, TIFF, HEIC and DNG files are always edited in place.

- **Settings › RAW edits** switches between "XMP sidecar for shoots PhotoShell ingested (recommended)" and "Always inside the RAW file". An existing sidecar is used either way, so it never goes stale.
- **Reading:** wherever PhotoShell shows or searches a RAW (badges, the viewer, both search engines, the catalog, the map, the inbox), the sidecar's values win; a field the sidecar doesn't have comes from the RAW. The viewer's full metadata has a **Sidecar** group.
- **Other steps:** Copyright, Scrub, Replace, Set GPS Location, GPS Gap Fill and Annotate (write mode) write the RAW in place, as before, and bring its existing sidecar in line for the fields they changed. They never create a sidecar.
- **Renames:** Geo Rename moves a RAW's sidecar with it (or neither, if the sidecar's new name is taken). Undo moves both back.
- **Undo:** a sidecar an edit created is removed by undoing that edit, if it's unchanged since. An existing sidecar gets its fields back. Runs › Changes shows a sidecar's fields under its RAW's name.
- **Lightroom:** on import it reads the sidecar's stars, caption, keywords and GPS. For a photo Lightroom already has, use Metadata › Read Metadata from Files only if Lightroom writes XMP itself ("Automatically write changes into XMP"); otherwise the read resets its develop settings. Picks stay in PhotoShell (Lightroom keeps flags in its catalog); a reject is written as rating −1.

## Drag-and-Drop

Drop a folder from your file manager onto the page to open it.

## Backup

Create a timestamped `.tar.gz` archive of the photo directory before processing. The **Estimate** button shows the archive size and available disk space before running.

## Keyboard Shortcuts

| Key | Action |
|-----|--------|
| `R` | Run |
| `/` | Open the folder menu (path box) |
| `V` | Validate the workflow |
| `?` | Show this help |
| `Ctrl/Cmd-A` | Select every photo that matches |
| `Esc` | Close an open dialog or the viewer; else clear the selection; with nothing selected, cancel a running pipeline |
| `←` / `→`, `Home` / `End` | In the viewer: previous / next photo, first / last |
| `Alt+↑` / `Alt+↓` | On a pipeline step's name: move it up / down |
| Arrows, `Enter` | In the grid: move, show in the inspector |
| `Space` | Open the viewer (`Ctrl/Cmd+Space` selects or deselects the photo) |
| `0`–`5`, `X`, `P`, `U` | Stars, reject, pick, clear the flags (the selected photos in the Grid view, the photo in the viewer, or the focused shot in the Cull) |
| Arrows, `Home` / `End`, `Z`, `Shift+X` | In the Cull: move between shots and scenes, 100% crop, reject the rest of the scene (see [Cull](#cull)) |
| `Ctrl/Cmd+Z` | In the viewer: undo the last change made there |
| `Enter` / `Esc` | On the map, after **Place selected photos…**: place at the centre / cancel |

Shortcuts are disabled while typing in a field.

## Other Controls

- **Reset** (bottom of the left column) resets all step settings to their defaults.
- Clicking a step again closes its settings; clicking in the photo area closes them too.

## Design

The UI follows a DaVinci Resolve-inspired dark aesthetic. See <a href="#" class="docs-internal-link" data-doc="design_system">DESIGN.md</a> for the full design system specification.
