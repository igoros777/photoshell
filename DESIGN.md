# PhotoShell Design System

Aesthetic reference: **DaVinci Resolve** — dark, dense, information-rich, professional.
Not Lightroom (too much whitespace), not a Bootstrap template (too generic).

![](./images/1scfw87n3m0zain63cj2bkd07o1.jpg)

## Color Palette

```
ROLE              CSS VARIABLE          HEX        USAGE
─────────────────────────────────────────────────────────────
App background    --ps-bg               #141414    Page body
Panel surface     --ps-surface          #1e1e1e    Sidebar, cards, panels
Hover surface     --ps-surface2         #272727    Hover states, elevated
Active surface    --ps-surface3         #303030    Pressed, active selections
Accent            --ps-accent           #d4845e    Primary actions, focus rings
Accent hover      --ps-accent-hover     #e09570    Accent hover state
Accent muted      --ps-accent-muted     #d4845e33  Subtle accent backgrounds (20%)
Primary text      --ps-text             #e0e0e0    Body text, headings
Secondary text    --ps-text-muted       #888888    Labels, descriptions
Disabled text     --ps-text-dim         #555555    Disabled, tertiary
Border            --ps-border           #333333    Dividers, panel borders
Success           --ps-success          #6b9b6b    Completed steps, good states
Warning           --ps-warning          #c9a227    Warnings, partial states
Danger            --ps-danger           #c45555    Errors, failures
```

### Color Rules
- No shadows. DaVinci Resolve uses 1px borders, not box-shadow. Flat is intentional.
- Hover states: `rgba(255,255,255,0.04)`. Active: `rgba(255,255,255,0.08)`.
- Accent is warm amber — darkroom warmth, not startup-orange.
- WCAG AA contrast verified: `#e0e0e0` on `#141414` = 13.5:1. `#888` on `#141414` = 5.5:1.

## Spacing

8px base grid. All spacing is a multiple of 4px.

```
TOKEN             CSS VARIABLE          SIZE
──────────────────────────────────────────────
Extra small       --ps-space-xs         4px
Small             --ps-space-sm         8px
Medium            --ps-space-md         12px
Large             --ps-space-lg         16px
Extra large       --ps-space-xl         24px
2x large          --ps-space-2xl        32px
```

### Spacing Rules
- Minimum gap between elements: 4px
- Section gaps: 12px
- Panel padding: 12px (compact), 16px (standard)
- Sidebar item padding: 8px 12px

## Typography

```
ROLE              FONT                           SIZE    WEIGHT  LINE-HEIGHT
─────────────────────────────────────────────────────────────────────────────
UI chrome         Inter, system-ui, sans-serif   13px    400     1.4
UI labels         Inter, system-ui, sans-serif   12px    600     1.4
UI heading        Inter, system-ui, sans-serif   14px    600     1.4
Page title        Inter, system-ui, sans-serif   16px    700     1.4
Metadata/code     JetBrains Mono, Cascadia Code  12px    400     1.6
Log panel         JetBrains Mono, Cascadia Code  12px    400     1.6
Badges            Inter, system-ui, sans-serif   11px    600     1.0
```

### Typography Rules
- Load Inter + JetBrains Mono via CDN (Google Fonts).
- Never use font-size below 11px.
- Metadata and file paths always use monospace.

## Border Radii

```
TOKEN             CSS VARIABLE          SIZE    USAGE
──────────────────────────────────────────────────────
Small             --ps-radius-sm        3px     Badges, tags, small elements
Medium            --ps-radius-md        6px     Panels, inputs, buttons
Large             --ps-radius-lg        8px     Modals, dialogs
```

## Transitions

```
TYPE              DURATION    EASING                           USAGE
────────────────────────────────────────────────────────────────────────
Hover             150ms       ease                             Background, color changes
Expand/collapse   250ms       cubic-bezier(0.2, 0, 0, 1)      Panels, sections, drawers
Fade              200ms       ease-out                         Opacity changes, toasts
Pulse (running)   1.5s        ease-in-out (infinite)           Pipeline running state
```

## Layout

### Desktop: the workspace (one CSS grid, `.ps-app`)

```
┌ HEADER (56px): PhotoShell │ [folder ▾ recent] │ 21 photos · GPS 62% · dates │ Library ✓ │ ⚠ │ ⚙ ┐
├──────────────┬──────────────────────────────────────────────────────┬──────────────┤
│ PIPELINE     │ [This folder|Library] [search… in:2025 camera:X-T3] ✨ │ INSPECTOR    │
│ 280px        │ chips: in: 2025 ×                                    │ 320px        │
│ steps,       │ GPS 13/21 ▸Fill GPS · Caption 0/21 ▸Annotate · …     │ (collapsible │
│ scrolls      │ [Grid] [Map] [Blur]                                  │  to 40px)    │
│              │ 63 photos in this folder and below  □ This level only│ photo or     │
│ ── sticky ── │ ┌──┐┌──┐┌──┐┌──┐  3 selected · All · None · Invert  │ step         │
│ ▶ Run 1 step │ └──┘└──┘└──┘└──┘                                     │ settings     │
│   on 3 photos│                                                      │              │
│ Preview …    │                                                      │              │
├──────────────┴──────────────────────────────────────────────────────┴──────────────┤
│ DRAWER: [Runs] [Log] [Preview]   status line                         ▴ (36px closed; │
│         resizable 120px–70% of the window when open)                                 │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

- **Photos stay visible** without scrolling at 1280×720 with a folder open; the photo area scrolls on its own and its rows never shrink.
- **Run and Preview are always visible:** the actions block is `position: sticky` at the bottom of the pipeline column.
- **Messages are not cards above the photos:** checks and advisories live behind the header badge (popover) and toasts; step-order concerns stay in the pipeline column above Run.
- Below 1100px the side columns narrow (240px / 280px). Below 768px the areas stack in one column (header, pipeline, photos, inspector, drawer) and the page scrolls.

### Pipeline column (top to bottom)
1. Location fallback
2. Preset dropdown + save/delete
3. Pipeline: the numbered steps in run order, then "+ Add step" (the grouped step checklist stays hidden as the form state)
4. Order warning (when the order has concerns)
5. Run (says what will happen), then Preview · Validate · Reset — sticky
6. Keyboard shortcuts reference (dimmed)

## Components

### Pipeline View (48px strip above main content)
- Rounded rectangles: 120×32px, step name inside
- Status icon left: ○ pending, ◉ running (pulsing), ✓ done, ✗ error
- Count badge right: "42" (files processed)
- Connected by thin lines (1px --ps-border)
- Running node: background `--ps-accent-muted`, pulsing animation

### Photo Grid
- A `role="listbox"` (`aria-multiselectable`) of `role="option"` tiles; columns `repeat(auto-fill, minmax(168px, 1fr))`, gap 8px
- Tile: 3:2 thumbnail (lazy-loaded via IntersectionObserver), file name in monospace with a middle ellipsis, subfolder (or, in library results, the folder as an accent link) in 11px muted text
- Badges top-left on `rgba(0,0,0,.7)`: pick flag (success colour), reject mark (danger colour) or ★N (warning colour), GPS (success colour), caption, keyword count, RAW (warning colour, monospace), video, Blur score (monospace); stock-check tags as before. A rejected photo's thumbnail is at 40% opacity
- Selected: 1px accent border, accent-muted background and a round accent check top-right; keyboard focus: 2px accent outline
- Missing (a search result whose file is gone): 45% opacity, "missing" in the danger colour, never selectable
- Hover: border brightens (no scale; flat)

### Pipeline Builder
- An ordered list (`role="list"`); each row: drag handle (grip, dim), step number (accent on accent-muted, 18px square), the step's icon and name (a button that opens its settings; it wraps rather than truncates), then 20px icon buttons: docs, ↑, ↓, × (danger on hover)
- Row: `--ps-surface2`, 1px border; the step whose settings are open has an accent border; rows the order warning is about have a warning border and an outlined number
- Dragging: the row at 50% opacity; the drop point is a 2px accent line above or below the row under the pointer
- "+ Add step" opens an inline list grouped like the steps, each with a tick, the name and its description in 11px muted text; unavailable steps are dim and say why

### Viewer
- A full-window `role="dialog"` (`aria-modal`) over the workspace: a 48px bar (prev/next, file name and folder, "N of M", Rotate, Download, Close) and, below it, the photo on near-black and a 360px side panel (`--ps-surface`, 1px left border)
- Side panel, top to bottom: the camera line; the editor (stars in the warning colour, reject in danger and pick in success when on; headline, caption, keyword chips; a status line); the tag filter; the tag groups (11px uppercase group names, then label/value rows with 1px dividers)
- Focus stays inside while it's open; Esc closes it and returns focus to the photo's tile. Under 900px the side panel goes below the photo.

### Map View
- OpenStreetMap tiles (street view only, no satellite toggle)
- Marker clusters (Leaflet.markercluster); clicking a cluster selects its photos
- Marker colors: by camera model (the same model always gets the same palette colour)
- Click marker: tooltip with thumbnail (120px) + filename + date + camera; markers are draggable
- Toolbar row: the coverage banner ("38 of 200 photos have GPS coordinates", or "Waiting for the run in this folder to finish…") and **Place selected photos…** (outline button)
- **No GPS tray**: a 200px column right of the map, heading "No GPS (N)", a help line, then 48×36 thumbnails with names; a selected item has the accent border and `--ps-accent-muted` fill; items are draggable (cursor `grab`), and the drag label is an accent pill ("Place 8 photos")
- Drop target: the map gets an inset 2px accent ring while a tray photo is over it
- Pick mode: a status strip in `--ps-accent-muted` ("Click where the 3 photos were taken · Enter: the centre · Esc: cancel"), a crosshair cursor and a 28px accent ring at the centre

### Inbox (bottom panel tab)
- The tab shows a count pill (accent) when suggestions wait
- Toolbar: summary ("3 photos with suggestions"), a "Show" field filter, **Approve all (N)** (primary)
- One card per photo: 120×90 thumbnail; name (600) and folder (muted); per field a tick label (Caption / Headline / Keywords), a muted "Now: …" line, then the editable suggestion (textarea for the caption, inputs for headline and comma-separated keywords); a "changed since" tag in amber when the photo changed after the suggestion; **Approve** (primary) and **Discard** (outline)
- Viewer: a pending suggestion sits under its field in a strip with a 2px accent left border: "Suggested: … · Use · Dismiss"

### Log Panel
- Background: #0f0f0f (darker than app bg)
- Line numbers: dim gray (#444), right-aligned, 3-char wide
- Font: JetBrains Mono 12px
- Auto-scroll to bottom (with "scroll lock" indicator if user scrolls up)
- Step headers: bright accent color, bold

### Blur Before/After
- CSS clip-path slider (no JS library)
- Draggable divider: 2px white line with circle handle
- Filmstrip below: horizontal scroll of scene photos (80×53px thumbnails)
- Selected frame highlighted with accent border
- Blur score overlaid on each filmstrip thumb

### Toast Notifications
- Position: bottom-right, 48px from edges
- Slide up animation (250ms)
- Auto-dismiss: 4s
- Background: --ps-surface2
- Left border: 3px solid (accent for success, danger for error, warning for warning)
- Max 3 visible, older ones collapse

### Drag-and-Drop Zone
- Visible when dragging over the page
- Full-page overlay with dashed border (2px dashed --ps-accent)
- Center text: "Drop folder here"
- Background: rgba(212, 132, 94, 0.08)

## Interaction States

```
FEATURE              | LOADING              | EMPTY                | ERROR                | SUCCESS
---------------------|----------------------|----------------------|----------------------|---------------------
Thumbnail grid       | Skeleton gray boxes  | "No photos" + browse | Broken icon + tooltip| Grid with badges
Map view             | Spinner overlay      | "No GPS data" banner | "Map unavailable"    | Clustered markers
Pipeline flowchart   | Gray nodes           | Shows enabled steps  | Red node with ✗      | Green nodes with ✓
Blur before/after    | Spinner              | "Run blur first"     | "File not found"     | Slider comparison
Preset dropdown      | N/A                  | "No presets" hint    | Toast error          | Populated dropdown
Undo button          | Spinner + text       | Disabled (grayed)    | Toast error          | Toast confirmation
Log panel            | "Waiting..."         | "Run workflow..."    | Red error lines      | "✓ All steps done"
Multi-folder         | Per-folder progress  | "No subfolders"      | Red badge on failed  | All folders green
```

## Accessibility

- All interactive elements: visible focus ring (2px solid --ps-accent)
- Sidebar step list: `<ul role="listbox">` with `aria-selected`
- Pipeline nodes: `aria-label` with status ("GPS Fill: completed")
- Color contrast: WCAG AA minimum for all text/background combos
- Minimum touch target: 44×44px
- Skip-to-main-content link
- Keyboard shortcuts: R (run), Esc (cancel), 1-9 (toggle steps), / (focus path)
  - Disabled when focus is in text input/textarea
