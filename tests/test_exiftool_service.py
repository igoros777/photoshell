"""The pooled stay_open exiftool service used for metadata reads."""

import subprocess
import threading

import pytest

from exiftool_service import ExifToolError, ExifToolService
from script_helpers import make_jpeg, needs_tools, write_stub


@pytest.fixture
def service():
    svc = ExifToolService(pool_size=2)
    yield svc
    svc.close()


@needs_tools("convert", "exiftool")
def test_service_json_reads_tags(tmp_path, service):
    jpg = make_jpeg(tmp_path / "a b.jpg", {"IPTC:Keywords": ["alpha", "beta"]})
    records = service.json([str(jpg)], ["-IPTC:Keywords"])
    assert len(records) == 1
    assert records[0]["SourceFile"] == str(jpg)
    assert records[0]["Keywords"] == ["alpha", "beta"]
    assert service.json([], ["-IPTC:Keywords"]) == []


@needs_tools("convert", "exiftool")
def test_service_binary_output(tmp_path, service):
    thumb = make_jpeg(tmp_path / "thumb.jpg", size="16x12", color="red")
    jpg = make_jpeg(tmp_path / "a.jpg")
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-ThumbnailImage<=%s" % thumb, str(jpg)], check=True)
    data = service.run(["-b", "-ThumbnailImage", str(jpg)])
    assert data == thumb.read_bytes()


@needs_tools("convert", "exiftool")
def test_service_concurrent_requests(tmp_path, service):
    files = [make_jpeg(tmp_path / ("f%d.jpg" % i), {"IPTC:Headline": "headline %d" % i}) for i in range(8)]
    results = {}

    def read(i):
        results[i] = service.json([str(files[i])], ["-IPTC:Headline"])[0]["Headline"]

    threads = [threading.Thread(target=read, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results == {i: "headline %d" % i for i in range(8)}


def test_service_timeout_respawns(tmp_path):
    log = tmp_path / "starts.log"
    stub = write_stub(tmp_path / "bin", "exiftool", 'echo start >> "%s"; sleep 100' % log)
    svc = ExifToolService(pool_size=1, exe=str(stub))
    try:
        for _ in range(2):
            with pytest.raises(ExifToolError):
                svc.run(["-ver"], timeout=1)
        assert log.read_text().splitlines() == ["start", "start"]
    finally:
        svc.close()


def test_service_rejects_newline_arg(service):
    with pytest.raises(ExifToolError):
        service.run(["-ver", "bad\nname.jpg"])


@needs_tools("exiftool")
def test_service_survives_many_calls(service):
    for _ in range(50):
        assert service.run(["-ver"]).strip()


@needs_tools("convert", "exiftool")
def test_file_metadata_endpoint_reads_through_service(client, tmp_path):
    jpg = make_jpeg(tmp_path / "a.jpg", {"IPTC:Headline": "Sunrise", "EXIF:Artist": "Jane"})
    iptc = client.get("/api/file_metadata", query_string={"path": str(jpg), "group": "iptc"}).get_json()
    assert iptc["metadata"]["IPTC:Headline"] == "Sunrise" and "SourceFile" not in iptc["metadata"]
    exif = client.get("/api/file_metadata", query_string={"path": str(jpg)}).get_json()
    assert exif["metadata"]["EXIF:Artist"] == "Jane"
