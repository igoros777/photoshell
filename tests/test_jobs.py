"""Job runner: cancel, idle timeout, partial-failure exit code, step exit status."""

import json
import threading
import time
import uuid

import app as app_module
from script_helpers import write_stub


def _new_job(labels, folders=None):
    job_id = uuid.uuid4().hex[:8]
    job = {"status": "running", "log": "", "current_step": 0, "steps": labels,
           "pid": None, "created_at": time.time()}
    if folders is not None:
        job["folders"] = [{"path": f, "name": f.rsplit("/", 1)[-1], "status": "pending"}
                          for f in folders]
        job["current_folder"] = 0
    with app_module.jobs_lock:
        app_module.jobs[job_id] = job
    return job_id


def _start(target, *args):
    t = threading.Thread(target=target, args=args, daemon=True)
    t.start()
    return t


def _job(job_id):
    with app_module.jobs_lock:
        return dict(app_module.jobs[job_id])


def test_cancel_stops_remaining_steps(client, tmp_path):
    steps = [{"label": "Slow", "cmd": ["bash", "-c", "sleep 5"]},
             {"label": "Next", "cmd": ["bash", "-c", "echo SECOND"]}]
    job_id = _new_job([s["label"] for s in steps])
    started = time.time()
    t = _start(app_module._run_pipeline, job_id, steps, str(tmp_path))
    time.sleep(0.5)
    assert client.post("/api/cancel/" + job_id).status_code == 200
    t.join(timeout=8)
    assert not t.is_alive()
    job = _job(job_id)
    assert job["status"] == "cancelled"
    assert "SECOND" not in job["log"]
    assert time.time() - started < 5


def test_cancel_stops_project_mode(client, tmp_path, monkeypatch):
    folders = []
    for name in ("f1", "f2", "f3"):
        (tmp_path / name).mkdir()
        folders.append(str(tmp_path / name))
    monkeypatch.setattr(app_module, "build_pipeline",
                        lambda data: [{"label": "Slow", "cmd": ["bash", "-c", "sleep 3"]}])
    job_id = _new_job(["Slow"], folders=folders)
    t = _start(app_module._run_project_pipeline, job_id, {}, folders)
    time.sleep(0.5)
    client.post("/api/cancel/" + job_id)
    t.join(timeout=8)
    assert not t.is_alive()
    job = _job(job_id)
    assert job["status"] == "cancelled"
    assert [f["status"] for f in job["folders"][1:]] == ["pending", "pending"]


def _run_single_step(cmd, cwd):
    job_id = _new_job(["Step"])
    result = {}
    t = _start(lambda: result.setdefault("rc", app_module._run_step(job_id, 0, cmd, cwd)))
    return job_id, t, result


def test_idle_timeout_kills_grandchildren(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "STEP_IDLE_TIMEOUT_SECONDS", 1)
    started = time.time()
    job_id, t, result = _run_single_step(["bash", "-c", "sleep 30 & sleep 30; wait"], str(tmp_path))
    t.join(timeout=10)
    assert not t.is_alive()
    assert result["rc"] != 0
    assert "[TIMEOUT]" in _job(job_id)["log"]
    assert time.time() - started < 6


def test_progressing_step_not_killed(tmp_path, monkeypatch):
    # Runs longer than the idle timeout overall, but never goes quiet for it.
    # 2 s leaves room for slow process spawns on a loaded machine.
    monkeypatch.setattr(app_module, "STEP_IDLE_TIMEOUT_SECONDS", 2)
    cmd = ["bash", "-c", "for i in $(seq 1 20); do echo $i; sleep 0.2; done"]
    job_id, t, result = _run_single_step(cmd, str(tmp_path))
    t.join(timeout=10)
    assert result["rc"] == 0
    assert "[TIMEOUT]" not in _job(job_id)["log"]


def test_partial_exit_continues(tmp_path):
    steps = [{"label": "Partial", "cmd": ["bash", "-c", "exit 3"]},
             {"label": "Next", "cmd": ["bash", "-c", "echo NEXT"]}]
    job_id = _new_job([s["label"] for s in steps])
    app_module._run_pipeline(job_id, steps, str(tmp_path))
    job = _job(job_id)
    assert job["status"] == "done"
    assert "NEXT" in job["log"]
    assert job["warnings"] == 1
    assert "Completed with warnings in 1 step(s)" in job["log"]


def test_summary_step_single_call(tmp_path, monkeypatch):
    stub = write_stub(tmp_path / "bin", "extract_photo_summary.sh", 'echo "ARGS:$*"')
    monkeypatch.setattr(app_module, "_script", lambda name: str(stub))
    with_loc = app_module._build_step("enable_extract_summary",
                                      {"enable_extract_summary": True, "photo_dir": str(tmp_path),
                                       "location_override": "Lewes, DE"})
    assert with_loc["cmd"] == ["bash", str(stub), "--location", "Lewes, DE", "."]
    without = app_module._build_step("enable_extract_summary",
                                     {"enable_extract_summary": True, "photo_dir": str(tmp_path)})
    assert without["cmd"] == ["bash", str(stub), "."]
    import subprocess
    out = subprocess.run(with_loc["cmd"], cwd=tmp_path, capture_output=True, text=True).stdout
    assert out.strip() == "ARGS:--location Lewes, DE ."


def test_progress_lines_hidden_and_reported(client, tmp_path):
    # The prefix is assembled at run time: the runner echoes the command into the log
    cmd = ["bash", "-c", "p=@@; printf '%sprogress {\"i\":1,\"n\":2,\"file\":\"a.jpg\"}\\nreal line\\n' \"$p\""]
    job_id, t, result = _run_single_step(cmd, str(tmp_path))
    t.join(timeout=10)
    log = _job(job_id)["log"]
    assert "real line" in log and "@@progress" not in log
    data = client.get("/api/log/" + job_id).get_json()
    assert data["progress"] == {"step": 0, "i": 1, "n": 2, "file": "a.jpg"}
    assert client.get("/api/status/" + job_id).get_json()["progress"] == data["progress"]


def test_progress_malformed_line_kept_in_log(client, tmp_path):
    job_id, t, _ = _run_single_step(["bash", "-c", "echo '@@progress {oops'"], str(tmp_path))
    t.join(timeout=10)
    assert "@@progress {oops" in _job(job_id)["log"]
    assert client.get("/api/log/" + job_id).get_json()["progress"] is None


def test_progress_env_set_for_steps(tmp_path):
    job_id, t, _ = _run_single_step(["bash", "-c", 'echo "P=$PHOTOSHELL_PROGRESS"'], str(tmp_path))
    t.join(timeout=10)
    assert "P=1" in _job(job_id)["log"]


def test_catalog_build_failure_marks_failed(client, tmp_path, monkeypatch):
    stub = write_stub(tmp_path / "bin", "catalog_build.sh", "echo boom; exit 1")
    monkeypatch.setattr(app_module, "_script", lambda name: str(stub))
    (tmp_path / "photos").mkdir()
    r = client.post("/api/catalog/build", data=json.dumps({"path": str(tmp_path / "photos")}),
                    content_type="application/json")
    job_id = r.get_json()["job_id"]
    deadline = time.time() + 5
    while time.time() < deadline and _job(job_id)["status"] == "running":
        time.sleep(0.1)
    assert _job(job_id)["status"] == "failed"


def test_status_and_log_report_warnings(client, tmp_path):
    steps = [{"label": "Partial", "cmd": ["bash", "-c", "echo some failed; exit 3"]},
             {"label": "Fine", "cmd": ["bash", "-c", "echo ok"]}]
    job_id = _new_job([s["label"] for s in steps])
    app_module._run_pipeline(job_id, steps, str(tmp_path))
    for url in ("/api/status/" + job_id, "/api/log/" + job_id):
        data = client.get(url).get_json()
        assert data["status"] == "done", url
        assert data["warnings"] == 1, url
        assert data["warning_steps"] == [0], url


def test_step_returns_when_stray_process_holds_pipe(tmp_path):
    # setsid moves the child out of the step's process group, so the group
    # kill cannot reach it, and it keeps the output pipe open for 8 s.
    started = time.time()
    job_id, t, result = _run_single_step(
        ["bash", "-c", "setsid sleep 8 & echo started; exit 0"], str(tmp_path))
    t.join(timeout=10)
    assert not t.is_alive()
    assert result["rc"] == 0
    log = _job(job_id)["log"]
    assert "started" in log and "[TIMEOUT]" not in log
    assert time.time() - started < 5


def test_cancel_sends_only_sigterm(client, tmp_path, monkeypatch):
    job_id, t, result = _run_single_step(["bash", "-c", "sleep 5"], str(tmp_path))
    time.sleep(0.5)
    timers = []
    real_timer = app_module.threading.Timer
    monkeypatch.setattr(app_module.threading, "Timer",
                        lambda *a, **k: timers.append(a) or real_timer(*a, **k))
    client.post("/api/cancel/" + job_id)
    t.join(timeout=8)
    assert not t.is_alive()
    assert timers == []   # the step's watchdog escalates; no blind SIGKILL on a bare pid
