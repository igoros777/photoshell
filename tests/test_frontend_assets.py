"""Frontend: offline assets, stable cache busting, working map tiles, Runs panel."""

import re

from script_helpers import REPO

CDN_HOSTS = ("cdn.jsdelivr.net", "fonts.googleapis.com", "fonts.gstatic.com", "unpkg.com",
             "cdnjs.cloudflare.com")


def _index(client):
    r = client.get("/")
    assert r.status_code == 200
    return r.get_data(as_text=True)


def test_index_has_no_cdn_urls(client):
    html = _index(client)
    for host in CDN_HOSTS:
        assert host not in html, host


def test_vendored_assets_served(client):
    html = _index(client)
    urls = sorted(set(re.findall(r'(?:src|href)="(/static/vendor/[^"?]+)', html)))
    assert len(urls) >= 8, urls
    for url in urls:
        assert client.get(url).status_code == 200, url


def test_vendored_css_font_urls_resolve(client):
    for css in ("/static/vendor/bootstrap-icons/bootstrap-icons.min.css", "/static/vendor/fonts/fonts.css"):
        text = client.get(css).get_data(as_text=True)
        refs = re.findall(r'url\("?([^")?#]+)', text)
        assert refs, css
        base = css.rsplit("/", 1)[0]
        for ref in refs:
            assert client.get(base + "/" + ref.lstrip("./")).status_code == 200, (css, ref)


def test_asset_version_stable(client):
    pattern = r'js/app\.js\?v=([0-9a-f]+)"'
    first = re.search(pattern, _index(client)).group(1)
    second = re.search(pattern, _index(client)).group(1)
    assert first == second and len(first) == 10


def test_map_uses_configured_tiles(client):
    html = _index(client)
    assert "window.PS_CONFIG" in html and "tile.openstreetmap.org" in html
    map_js = (REPO / "ui" / "flask" / "static" / "js" / "modules" / "map.js").read_text()   # the map lives here since 2.2
    assert "cartocdn" not in map_js
    assert "PS_CONFIG.tileUrl" in map_js


def test_runs_panel_replaces_old_undo(client):
    html = _index(client)
    assert 'id="runs-panel"' in html and 'id="runs-list"' in html
    assert 'id="btn-undo"' not in html
    app_js = (REPO / "ui" / "flask" / "static" / "js" / "app.js").read_text()
    for needed in ("/api/runs", "live_job_id", "needs_confirm", "no_undo", "/undo"):
        assert needed in app_js, needed
    assert '"/api/undo"' not in app_js and "/api/undo/check" not in app_js
    assert "checkUndoAvailable" not in app_js


def test_help_text_no_longer_claims_order_shown():
    help_md = (REPO / "docs" / "web_ui_help.md").read_text()
    assert "Steps run in the order shown" not in help_md
    assert "order you enable them" in help_md


def test_app_css_and_js_have_no_cdn_urls():
    for rel in ("static/css/style.css", "static/js/app.js"):
        text = (REPO / "ui" / "flask" / rel).read_text()
        for host in CDN_HOSTS:
            assert host not in text, (rel, host)


def test_docs_images_served(client):
    assert client.get("/images/14kej7c98tnlup988xaxeaf1njo.jpg").status_code == 200
    assert client.get("/images/../ui/flask/app.py").status_code == 404
    assert client.get("/images/%2e%2e/VERSION").status_code == 404


def test_preview_panel_present(client):
    html = _index(client)
    for el in ('id="btn-preview"', 'id="preview-panel"', 'id="btn-apply"', 'id="preview-sections"'):
        assert el in html, el
    app_js = (REPO / "ui" / "flask" / "static" / "js" / "app.js").read_text()
    for needed in ("/api/preview", "data.files", "Apply to ", "written by the model"):
        assert needed in app_js, needed


def test_module_entry_loaded_with_version(client):
    html = _index(client)
    assert re.search(r'<script type="module" src="/static/js/main\.js\?v=[0-9a-f]{10}">', html), html[-800:]


def test_asset_version_covers_modules(tmp_path):
    import app as app_module
    for rel, text in (("static/js/app.js", "a"), ("static/css/style.css", "b"), ("static/js/main.js", "c"),
                      ("static/js/modules/store.js", "d")):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    first = app_module._asset_version(str(tmp_path))
    (tmp_path / "static/js/modules/store.js").write_text("changed")
    assert app_module._asset_version(str(tmp_path)) != first


# ---- Phase 2a workspace layout ----

from html.parser import HTMLParser  # noqa: E402

LEGACY_IDS = [
    "workflow-form", "photo_dir", "btn-browse", "btn-validate", "folder-status", "location_override",
    "preset-select", "btn-run", "btn-preview", "btn-cancel", "btn-validate-workflow", "btn-reset",
    "pipeline-strip", "inspector-panel", "inspector-title", "inspector-content", "order-warning",
    "validation-result", "advisory-panel", "photo-thumbs", "photo-thumbs-grid",   # folder-meta-stats -> ps-coverage
    "map-view", "blur-view", "pipeline-progress", "log-panel", "preview-panel", "runs-panel",
    "runs-list", "header-meta", "photoPreviewModal", "folderBrowserModal",
]


class _Tree(HTMLParser):
    """Element ids with their ancestors' ids/classes, plus each <button>'s name."""

    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}

    def __init__(self):
        super().__init__()
        self.stack, self.ids, self.buttons, self._button = [], {}, [], None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id"):
            self.ids[a["id"]] = [(t, d.get("id"), d.get("class", "")) for t, d in self.stack]
        if tag == "button":
            self._button = {"attrs": a, "text": ""}
        if tag not in self.VOID:
            self.stack.append((tag, a))

    def handle_endtag(self, tag):
        if tag == "button" and self._button is not None:
            self.buttons.append(self._button)
            self._button = None
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if self._button is not None:
            self._button["text"] += data


def _tree(client):
    t = _Tree()
    t.feed(_index(client))
    return t


def _inside(tree, element_id, container_class=None, container_id=None):
    for _tag, cid, cls in tree.ids[element_id]:
        if container_id and cid == container_id:
            return True
        if container_class and container_class in cls.split():
            return True
    return False


def test_workspace_layout_regions(client):
    html = _index(client)
    for cls in ("ps-app", "ps-pipeline", "ps-canvas", "ps-inspector", "ps-drawer"):
        assert re.search(r'class="[^"]*\b%s\b' % cls, html), cls
    tree = _tree(client)
    for element_id in ("ps-folder-button", "ps-folder-menu", "ps-settings-button", "ps-status-badge",
                       "ps-drawer-toggle", "ps-inspector-toggle"):
        assert element_id in tree.ids, element_id
    assert _inside(tree, "photo_dir", container_id="ps-folder-menu")
    assert _inside(tree, "btn-run", container_class="ps-pipeline")
    assert _inside(tree, "photo-thumbs", container_class="ps-canvas")
    assert _inside(tree, "inspector-panel", container_class="ps-inspector")
    for element_id in ("runs-panel", "log-panel", "preview-panel"):
        assert _inside(tree, element_id, container_class="ps-drawer"), element_id


def test_legacy_ids_still_present(client):
    tree = _tree(client)
    missing = [i for i in LEGACY_IDS if i not in tree.ids]
    assert not missing


def test_every_button_has_an_accessible_name(client):
    unnamed = [b["attrs"].get("id") or b["attrs"].get("class") for b in _tree(client).buttons
               if not b["text"].strip() and not b["attrs"].get("aria-label") and not b["attrs"].get("title")]
    assert unnamed == []


def test_drawer_tabs_are_accessible(client):
    html = _index(client)
    for tab in ("runs", "log", "preview"):
        assert re.search(r'role="tab"[^>]*data-tab="%s"|data-tab="%s"[^>]*role="tab"' % (tab, tab), html), tab
    assert 'role="tablist"' in html and 'role="separator"' in html


def test_run_and_preview_pinned_in_pipeline(client):
    tree = _tree(client)
    for element_id in ("btn-run", "btn-preview", "btn-run-label"):
        assert _inside(tree, element_id, container_class="sidebar-actions"), element_id
        assert _inside(tree, element_id, container_class="ps-pipeline"), element_id
    css = (REPO / "ui" / "flask" / "static" / "css" / "style.css").read_text()
    assert re.search(r"\.ps-pipeline \.sidebar-actions \{[^}]*position: sticky", css)


def test_old_cards_left_the_photo_area(client):
    html = _index(client)
    js = (REPO / "ui" / "flask" / "static" / "js" / "app.js").read_text()
    assert "Select a workflow step" not in html and "Select a workflow step" not in js
    tree = _tree(client)
    for element_id in ("validation-result", "advisory-panel"):
        assert _inside(tree, element_id, container_id="ps-status-popover"), element_id
    assert _inside(tree, "order-warning", container_class="ps-pipeline")
    for element_id in ("validation-result", "advisory-panel", "order-warning", "inspector-panel"):
        assert not _inside(tree, element_id, container_class="ps-canvas"), element_id
    assert "ps-inspector-photo" in tree.ids and _inside(tree, "ps-inspector-photo", container_class="ps-inspector")


def test_grid_is_an_accessible_listbox(client):
    html = _index(client)
    grid = re.search(r'<div[^>]*id="photo-thumbs-grid"[^>]*>', html).group(0)
    assert 'role="listbox"' in grid and 'aria-multiselectable="true"' in grid and "aria-label=" in grid
    tree = _tree(client)
    for element_id in ("ps-this-level", "ps-selection-bar", "ps-selection-count", "ps-grid-count"):
        assert _inside(tree, element_id, container_id="photo-thumbs"), element_id
    module = (REPO / "ui" / "flask" / "static" / "js" / "modules" / "grid.js").read_text()
    assert 'role", "option"' in module or "role=\"option\"" in module
    assert "aria-selected" in module


def test_old_grid_code_moved_to_module():
    js = (REPO / "ui" / "flask" / "static" / "js" / "app.js").read_text()
    for name in ("function fetchPhotoThumbs", "function renderPhotoThumbGrid", "function initThumbObserver",
                 "function _applyThumbSummaries", "function enrichThumbsFromCatalog"):
        assert name not in js, name


REMOVED_SEARCH_IDS = (
    "tab-structured tab-text tab-catalog tab-ai-search search-recursive panel-structured btn-discover-fields "
    "discover-status structured-fields exif-filter-list iptc-filter-list add-field-select btn-structured-search "
    "btn-structured-cancel structured-search-status structured-results-header search-results panel-text "
    "search-query search-fields search-media-types search-copy-to btn-search-browse-copy btn-search-validate-copy "
    "search-copy-status search-fzf btn-search btn-search-cancel text-search-results panel-catalog "
    "catalog-search-query btn-catalog-search btn-catalog-discover catalog-discover-status catalog-structured-fields "
    "catalog-exif-filter-list catalog-iptc-filter-list catalog-add-field btn-catalog-structured-search "
    "catalog-structured-status catalog-results catalog-results-header catalog-results-grid "
    "catalog-results-pagination panel-ai-search ai-search-no-catalog ai-search-controls ai-search-query "
    "btn-ai-search btn-ai-search-cancel ai-search-status ai-search-results ai-search-results-header "
    "ai-search-results-grid ai-search-results-pagination search-log"
).split()


def test_old_search_panel_removed(client):
    html = _index(client)
    js = (REPO / "ui" / "flask" / "static" / "js" / "app.js").read_text()
    tree = _tree(client)
    still_there = [i for i in REMOVED_SEARCH_IDS if i in tree.ids]
    assert still_there == []
    assert 'class="search-panel"' not in html
    dead = [i for i in REMOVED_SEARCH_IDS if 'getElementById("%s")' % i in js or "getElementById('%s')" % i in js]
    assert dead == []


def test_filterbar_and_moved_controls(client):
    tree = _tree(client)
    for element_id in ("ps-filterbar", "ps-query", "ps-query-chips", "ps-suggest", "ps-search-notes",
                       "ps-ai-button", "ps-ai-menu", "ps-ai-run"):
        assert _inside(tree, element_id, container_class="ps-canvas"), element_id
    html = _index(client)
    query = re.search(r'<input[^>]*id="ps-query"[^>]*>', html).group(0)
    assert "aria-label=" in query and 'role="combobox"' in query
    assert re.search(r'data-scope="folder"', html) and re.search(r'data-scope="library"', html)
    # the AI options move into the menu; catalog management into settings
    for element_id in ("ais-model-select", "ais-prompt-select", "ais-prompt-text"):
        assert _inside(tree, element_id, container_id="ps-ai-menu"), element_id
    for element_id in ("search-dir", "catalog-status", "btn-catalog-build", "btn-catalog-update",
                       "btn-catalog-prune", "btn-catalog-remove", "catalog-log"):
        assert _inside(tree, element_id, container_id="ps-settings"), element_id


def test_coverage_chips_and_copy_action(client):
    tree = _tree(client)
    assert _inside(tree, "ps-coverage", container_class="ps-canvas")
    assert "folder-meta-stats" not in tree.ids
    html = _index(client)
    assert re.search(r'<button[^>]*data-action="copy"[^>]*>\s*Copy selected to', html)
    js = (REPO / "ui" / "flask" / "static" / "js" / "app.js").read_text()
    for name in ("enableStep:", "pickFolder:"):
        assert name in js, name
    for gone in ("function fetchFolderMetaStats", "function renderFolderMetaStats", "function updateHeaderMeta"):
        assert gone not in js, gone


def test_run_and_preview_use_the_selection():
    js = (REPO / "ui" / "flask" / "static" / "js" / "app.js").read_text()
    assert "shapeRequest(collectFormData()).then(startPipeline" in js
    assert "shapeRequest(collectFormData()).then(startPreview" in js
    assert js.count("detectedSubfolders.map") == 1          # only the no-modules fallback


def test_viewer_overlay_is_an_accessible_dialog(client):
    html = _index(client)
    viewer = re.search(r'<div[^>]*id="ps-viewer"[^>]*>', html).group(0)
    assert 'role="dialog"' in viewer and 'aria-modal="true"' in viewer and "aria-labelledby=" in viewer
    tree = _tree(client)
    for element_id in ("ps-viewer-img", "ps-viewer-prev", "ps-viewer-next", "ps-viewer-rotate",
                       "ps-viewer-download", "ps-viewer-close", "ps-viewer-filter", "ps-viewer-meta",
                       "ps-viewer-line", "ps-viewer-title"):
        assert _inside(tree, element_id, container_id="ps-viewer"), element_id
    assert re.search(r'<input[^>]*id="ps-viewer-filter"[^>]*aria-label=', html)
    assert re.search(r'<a[^>]*id="ps-viewer-download"[^>]*aria-label=', html)
    grid = (REPO / "ui" / "flask" / "static" / "js" / "modules" / "grid.js").read_text()
    assert "openViewer" in grid and "openPhotoPreview" not in grid
    main = (REPO / "ui" / "flask" / "static" / "js" / "main.js").read_text()
    assert "initViewer" in main


def test_rating_keys_are_documented(client):
    html = _index(client)
    shortcuts = re.search(r'<div class="sidebar-shortcuts">(.*?)</div>', html, re.S).group(1)
    for key in ("Space", "0", "5", "X", "P", "U"):
        assert "<kbd>%s</kbd>" % key in shortcuts, key
    help_text = (REPO / "docs" / "web_ui_help.md").read_text()
    assert "**Space** opens the viewer" in help_text and "Ctrl/Cmd+Space" in help_text
    assert "`0`\u2013`5`" in help_text and "`X`" in help_text and "`P`" in help_text and "`U`" in help_text


def test_pipeline_builder_markup(client):
    import json as _json
    from functions.constants import DEFAULT_STEP_ORDER
    html = _index(client)
    builder = re.search(r'<(ol|ul)[^>]*id="ps-builder"[^>]*>', html).group(0)
    assert 'role="list"' in builder and "aria-label=" in builder
    tree = _tree(client)
    for element_id in ("ps-builder", "ps-add-step-button", "ps-add-step"):
        assert _inside(tree, element_id, container_class="ps-pipeline"), element_id
    assert re.search(r'<button[^>]*id="ps-add-step-button"[^>]*aria-expanded="false"', html)
    assert re.search(r'<div[^>]*id="sidebar-steps"[^>]*\bhidden\b', html), "the checklist stays as the form state, hidden"
    config = _json.loads(re.search(r"window\.PS_CONFIG = (\{.*?\});</script>", html).group(1))
    assert config["stepOrder"] == DEFAULT_STEP_ORDER
    main = (REPO / "ui" / "flask" / "static" / "js" / "main.js").read_text()
    assert "initBuilder" in main


def test_presets_keep_the_order():
    app_js = (REPO / "ui" / "flask" / "static" / "js" / "app.js").read_text()
    save = app_js[app_js.index('btnPresetSave.addEventListener("click"'):][:1200]
    assert "delete config.step_order" not in save
    apply = app_js[app_js.index("function applyPreset(config)"):][:3000]
    # steps go through the click's change path, then the saved order
    assert "setStepEnabled(" in apply and "restoreOrder(" in apply and "setStepOrder(" in apply


def test_help_page_doc_links_resolve(client):
    help_text = (REPO / "docs" / "web_ui_help.md").read_text()
    keys = set(re.findall(r'data-doc="([^"]+)"', help_text))
    assert "edit_metadata" in keys
    for key in keys:
        assert client.get("/api/docs/" + key).status_code == 200, key


def test_viewer_keeps_the_keyboard():
    """Final review C2: a click that disabled a control dropped focus to <body>,
    so the viewer's keys stopped working and R reached app.js's Run."""
    js = REPO / "ui" / "flask" / "static" / "js"
    app_js = (js / "app.js").read_text()
    shortcuts = app_js[app_js.index("// ---- Keyboard shortcuts ----"):][:900]
    assert "ps-viewer-open" in shortcuts                      # app.js's shortcuts stand down under the viewer
    viewer = (js / "modules" / "viewer.js").read_text()
    capture = re.search(r'doc\.addEventListener\("keydown", \(e\) => \{\s*if \(!isOpen\(\)(.*?)\n  \}, true\);', viewer, re.S)
    assert capture and "handleKey(e)" in capture.group(1)      # keys outside the dialog reach it too
    assert ".inert = true" in viewer                           # the workspace behind it can't take focus
    assert not re.search(r"\.disabled = (true|!edits|stepIndex)", viewer)   # focus never falls out of a control


def test_grid_keys_are_never_swallowed():
    """Final review I3: a second key while the first selection edit was saving was dropped."""
    main = (REPO / "ui" / "flask" / "static" / "js" / "main.js").read_text()
    keys = main[main.index("function initSelectionKeys"):main.index("legacy().then(")]
    assert "if (busy) return" not in keys
    assert "optimistic" in keys                    # tiles show the change at once, so the next key sees it


def test_page_warns_before_closing_with_unsaved_edits():
    """Final review (minor 11, re-graded): edits waiting behind a run were lost
    silently if the tab was closed."""
    main = (REPO / "ui" / "flask" / "static" / "js" / "main.js").read_text()
    hook = re.search(r'addEventListener\("beforeunload", \(e\) => \{(.*?)\n  \}\);', main, re.S)
    assert hook and "edits.pending()" in hook.group(1) and "preventDefault" in hook.group(1)


def test_show_originals_switch_has_an_accessible_name(client):
    html = client.get("/").get_data(as_text=True)
    assert re.search(r'<label[^>]*id="ps-show-originals-label"[^>]*>\s*<input type="checkbox" id="ps-show-originals"', html)
    assert 'id="ps-show-originals-count"' in html
    m = re.search(r'id="ps-show-originals-label"[^>]*>(.*?)</label>', html, re.S)
    assert "Show originals" in m.group(1)


def test_map_tray_and_place_button_have_accessible_names(client):
    html = client.get("/").get_data(as_text=True)
    assert re.search(r'<aside[^>]*id="ps-map-tray"[^>]*aria-labelledby="ps-map-tray-heading"', html)
    assert re.search(r'id="ps-map-tray-heading"[^>]*>No GPS', html)
    assert re.search(r'<button[^>]*id="ps-map-place"[^>]*>[^<]*(<i[^>]*></i>\s*)?Place selected photos\u2026', html)


def test_app_js_no_longer_reads_gps_data():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "ui" / "flask" / "static" / "js" / "app.js").read_text()
    assert "/api/gps_data" not in src and "function initMap" not in src


def test_annotate_steps_send_to_the_inbox_by_default(client):
    html = client.get("/").get_data(as_text=True)
    for prefix in ("desc", "kw", "hl"):
        assert re.search(r'<input[^>]*name="%s_inbox"[^>]*id="%s-inbox"[^>]*checked' % (prefix, prefix), html)
        assert re.search(r'<label[^>]*for="%s-inbox"[^>]*>Send to the inbox' % prefix, html)


def test_inbox_tab_and_panel(client):
    html = client.get("/").get_data(as_text=True)
    assert re.search(r'<button[^>]*role="tab"[^>]*id="ps-tab-inbox"[^>]*aria-controls="ps-drawer-inbox"', html)
    assert re.search(r'id="ps-tab-inbox"[^>]*>(?:(?!</button>).)*Inbox(?:(?!</button>).)*id="ps-inbox-count"', html, re.S)
    assert re.search(r'id="ps-drawer-inbox"[^>]*role="tabpanel"[^>]*aria-labelledby="ps-tab-inbox"', html)
    for needed in ('id="ps-inbox-list"', 'id="ps-inbox-approve-all"', 'id="ps-inbox-filter"'):
        assert needed in html, needed


def test_apply_preset_resets_inputs_the_preset_lacks():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "ui" / "flask" / "static" / "js" / "app.js").read_text()
    body = src[src.index("function applyPreset(config)"):]
    body = body[:body.index("btnPresetSave.addEventListener")]
    assert "defaultChecked" in body and "defaultValue" in body


def test_coverage_chip_adds_its_step_in_canonical_order():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "ui" / "flask" / "static" / "js" / "app.js").read_text()
    body = src[src.index("enableStep: function(enableKey)"):]
    body = body[:body.index("pickFolder:")]
    assert "insertCanonical" in body and "setStepEnabled(" in body and "cb.click()" not in body
    main = (Path(__file__).resolve().parents[1] / "ui" / "flask" / "static" / "js" / "main.js").read_text()
    assert re.search(r"window\.PS_BUILDER = \{[^}]*insertCanonical", main)


def test_runs_panel_offers_no_undo_for_an_ingest():
    app_js = (REPO / "ui" / "flask" / "static" / "js" / "app.js").read_text()
    body = app_js[app_js.index("function runCanUndo(run)"):]
    body = body[:body.index("\n    }\n")]
    assert "run.undoable === false" in body
    assert "can't be undone" in app_js[app_js.index("function runSummary(run)"):]


def test_ingest_menu_item_and_dialog_fields_have_names(client):
    html = client.get("/").get_data(as_text=True)
    tree = _tree(client)
    assert _inside(tree, "btn-ingest", container_id="ps-folder-menu")
    assert re.search(r'<button[^>]*id="btn-ingest"[^>]*>\s*<i[^>]*></i>\s*Ingest from card', html)
    assert re.search(r'<dialog[^>]*id="ps-ingest"[^>]*aria-labelledby="ps-ingest-title"', html)
    for field in ("ps-ingest-source", "ps-ingest-mode", "ps-ingest-date", "ps-ingest-name", "ps-ingest-shoot"):
        assert re.search(r'<label[^>]*for="%s"' % field, html), field
    for element_id in ("ps-ingest-summary", "ps-ingest-start", "ps-ingest-preview", "ps-ingest-cancel",
                       "ps-ingest-open-cull", "ps-ingest-open-shoot", "ps-ingest-hint", "ps-ingest-bar"):
        assert element_id in tree.ids, element_id
    assert re.search(r'id="ps-ingest-status"[^>]*role="status"', html)
    assert re.search(r'<progress[^>]*id="ps-ingest-bar"[^>]*aria-label=', html)


def test_geo_steps_name_their_place_source(client):
    html = client.get("/").get_data(as_text=True)
    assert "Requires <code>GEOCODIO_API_KEY</code>" not in html
    for key in ("enable_gps_set_loc", "enable_extract_summary", "enable_geo_rename", "enable_gopro"):
        assert 'data-places-note="%s"' % key in html, key
    assert html.count("or the offline places from Settings") >= 4
    app_js = (REPO / "ui" / "flask" / "static" / "js" / "app.js").read_text()
    gate = app_js[app_js.index("function checkPlaces()"):]
    assert "env.places_source" in gate and "ps:places" in app_js


def test_settings_places_section_has_named_controls(client):
    html = client.get("/").get_data(as_text=True)
    assert re.search(r'<section[^>]*id="ps-places"[^>]*aria-labelledby="ps-places-title"', html)
    assert re.search(r'id="ps-places-status"[^>]*role="status"', html)
    assert re.search(r'<button[^>]*id="ps-places-download"[^>]*>\s*<i[^>]*></i>\s*<span[^>]*>Download offline places', html)
    assert re.search(r'<button[^>]*id="ps-places-remove"[^>]*>Remove</button>', html)
    assert re.search(r'<label[^>]*for="ps-places-mode"', html)
    assert "CC BY 4.0" in html and "GeoNames" in html


def test_settings_raw_edits_section(client):
    html = client.get("/").get_data(as_text=True)
    assert re.search(r'<section[^>]*id="ps-raw-edits"[^>]*aria-labelledby="ps-raw-edits-title"', html)
    assert re.search(r'<label[^>]*for="ps-raw-edits-mode"', html)
    m = re.search(r'<select[^>]*id="ps-raw-edits-mode"[^>]*>(.*?)</select>', html, re.S)
    assert m and 'value="sidecar"' in m.group(1) and 'value="inside"' in m.group(1)
    assert "XMP sidecar for shoots PhotoShell ingested (recommended)" in m.group(1)
    assert "Always inside the RAW file" in m.group(1)
    assert "Read Metadata from Files" in html


def test_cull_tab_and_controls_have_names(client):
    html = client.get("/").get_data(as_text=True)
    tree = _tree(client)
    assert re.search(r'<button[^>]*class="content-tab"[^>]*data-view="cull"[^>]*id="tab-cull"[^>]*>\s*<i[^>]*></i>\s*Cull', html)
    assert _inside(tree, "tab-cull", container_id="content-view-tabs")
    assert _inside(tree, "cull-view", container_id="photo-thumbs")
    for field in ("ps-cull-group", "ps-cull-gap", "ps-cull-similarity"):
        assert re.search(r'<label[^>]*for="%s"' % field, html), field
    for element_id in ("ps-cull-pick-best", "ps-cull-move-rejects", "ps-cull-cancel", "ps-cull-prepare",
                       "ps-cull-scene", "ps-cull-strip", "ps-cull-focus", "ps-cull-elsewhere", "ps-cull-crop",
                       "ps-cull-summary"):
        assert element_id in tree.ids, element_id
    assert re.search(r'id="ps-cull-status"[^>]*role="status"', html)
    assert re.search(r'id="ps-cull-strip"[^>]*role="listbox"[^>]*aria-label="[^"]+"', html)


def test_grid_keys_only_in_the_thumbnails_view():
    """With the Map or the Cull shown, 0-5/X/P/U must not also edit the grid's selection."""
    js = REPO / "ui" / "flask" / "static" / "js"
    main = (js / "main.js").read_text()
    keys = main[main.index("function initSelectionKeys"):main.index("legacy().then(")]
    assert 'getElementById("photo-thumbs-grid").style.display === "none"' in keys
    assert re.search(r'view: \["thumbs", "map", "blur", "cull"\]', main)
    assert "initCull(" in main
    app_js = (js / "app.js").read_text()
    switch = app_js[app_js.index("function switchContentView"):app_js.index("function showContentViewTabs")]
    assert '"cull-view"' in switch


def test_viewer_similar_list_has_a_name(client):
    html = client.get("/").get_data(as_text=True)
    tree = _tree(client)
    assert _inside(tree, "ps-viewer-similar", container_id="ps-viewer")
    assert re.search(r'id="ps-viewer-similar"[^>]*aria-labelledby="ps-viewer-similar-label"', html)
    assert re.search(r'<ul[^>]*id="ps-viewer-similar-list"', html)


# ---- 2.4.3: a GPS step placed after a step that uses GPS gets a step-order note ----

GPS_STEPS = ("enable_gps_gap_fill", "enable_gps_set_loc", "enable_sync_exif")
GPS_USERS = ("enable_annotate_desc", "enable_annotate_kw", "enable_annotate_hl", "enable_extract_summary",
             "enable_geo_rename", "enable_gopro")


def test_every_gps_step_comes_before_the_steps_that_use_gps():
    app_js = (REPO / "ui" / "flask" / "static" / "js" / "app.js").read_text()
    start = app_js.index("var ORDER_RULES = [")
    block = app_js[start:app_js.index("];", start)]
    pairs = set(re.findall(r'before: "(\w+)",\s*after: "(\w+)"', block))
    missing = [(g, u) for g in GPS_STEPS for u in GPS_USERS if (g, u) not in pairs]
    assert not missing, missing
