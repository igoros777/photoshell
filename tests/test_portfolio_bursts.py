"""The portfolio review: shoots and bursts — a burst counted once, kept when it holds a pick."""

import portfolio
from nearly_helpers import frame, when
from portfolio_helpers import CAMERA, make_shoot, score
from script_helpers import needs_tools

pytestmark = needs_tools("convert", "exiftool")


def _names(paths):
    return [p.rsplit("/", 1)[-1] for p in paths]


def test_shoots_under_a_library_and_a_shoot(tmp_path):
    a = make_shoot(tmp_path, "2026-10-10 A", [(1, 40, 0, 1)])
    b = make_shoot(tmp_path, "2026-11-20 B", [(1, 40, 0, 2)])
    (tmp_path / "portfolio").mkdir()
    frame(tmp_path / "portfolio" / "best.jpg", 3)
    assert portfolio.shoots_under(str(tmp_path)) == [str(a), str(b)]
    assert portfolio.shoots_under(str(a)) == [str(a)]


def test_a_burst_of_near_identical_frames_counts_once(tmp_path):
    layout = [(n, 40, n - 1, 1) for n in range(1, 6)] + [(6, 40, 5, 6)]
    shoot = make_shoot(tmp_path, "s", layout)
    bursts = portfolio.bursts_of(str(shoot))
    assert [len(b["frames"]) for b in bursts] == [5, 1]                     # (by time alone: one of six)
    assert all(not b["kept"] and not b["rejects"] for b in bursts)


def test_a_burst_is_kept_when_any_frame_is_a_pick(tmp_path):
    layout = [(1, 40, 0, 1), (2, 40, 1, 1), (3, 40, 2, 1), (4, 45, 0, 7), (5, 45, 1, 7)]
    shoot = make_shoot(tmp_path, "s", layout, exports=(3,), soft=(4,))
    first, second = portfolio.bursts_of(str(shoot))
    assert first["kept"] and _names([first["rep"]]) == ["DSC_0003.JPG"]
    assert not second["kept"] and _names([second["rep"]]) == ["DSC_0005.JPG"]     # (the sharper of the two)
    assert second["sharpness"] is not None and second["time"] is not None and second["hash"]


def test_rejects_only_when_asked(tmp_path):
    shoot = make_shoot(tmp_path, "s", [(1, 40, 0, 1)])
    rejected = shoot / "_rejects" / "photo_cameras" / "Z9" / "photos" / "jpg" / "DSC_0010.JPG"
    frame(rejected, 10, when(50, 0, 10))
    (rejected.parent.parent / "raw").mkdir(exist_ok=True)
    score(rejected.parent.parent)
    assert all(not b["rejects"] for b in portfolio.bursts_of(str(shoot)))
    with_rejects = portfolio.bursts_of(str(shoot), include_rejects=True)
    assert [b["rejects"] for b in with_rejects].count(True) == 1
    assert _names([b["rep"] for b in with_rejects if b["rejects"]]) == ["DSC_0010.JPG"]
