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
    app_js = (REPO / "ui" / "flask" / "static" / "js" / "app.js").read_text()
    assert "cartocdn" not in app_js
    assert "PS_CONFIG.tileUrl" in app_js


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
    "validation-result", "advisory-panel", "folder-meta-stats", "photo-thumbs", "photo-thumbs-grid",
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
