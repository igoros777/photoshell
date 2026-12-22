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
