"""The portfolio review: what a pixel can show (portfolio.local_traits)."""

import io
import random

from PIL import Image

import portfolio

SIZE = (768, 512)


def _jpeg(img):
    out = io.BytesIO()
    img.save(out, "JPEG", quality=92)
    return out.getvalue()


def _flat(rgb):
    return Image.new("RGB", SIZE, rgb)


def _noise(img, box, seed=1):
    rng = random.Random(seed)
    x0, y0, x1, y1 = box
    px = img.load()
    for x in range(x0, x1):
        for y in range(y0, y1):
            v = rng.randrange(256)
            px[x, y] = (v, v, v)
    return img


def test_saturation_bands():
    assert portfolio.local_traits(_jpeg(_flat((128, 128, 128))))["saturation"] == "low"
    vivid = _flat((220, 20, 20))
    vivid.paste((20, 200, 20), (0, 0, 384, 512))
    assert portfolio.local_traits(_jpeg(vivid))["saturation"] == "high"
    assert portfolio.local_traits(_jpeg(_flat((166, 128, 108))))["saturation"] == "medium"


def test_tonal_range():
    assert portfolio.local_traits(_jpeg(_flat((128, 128, 128))))["tonal_range"] == "narrow"
    ramp = Image.linear_gradient("L").resize(SIZE).convert("RGB")
    assert portfolio.local_traits(_jpeg(ramp))["tonal_range"] == "wide"


def test_crushed_shadows():
    img = _flat((200, 200, 200))
    img.paste((0, 0, 0), (0, 0, 230, 512))                      # (30% pure black)
    assert portfolio.local_traits(_jpeg(img))["shadows"] == "crushed"
    assert portfolio.local_traits(_jpeg(_flat((200, 200, 200))))["shadows"] == "open"


def test_where_the_sharpness_is():
    w, h = SIZE
    centre = _noise(_flat((128, 128, 128)), (w // 3, h // 3, 2 * w // 3, 2 * h // 3))
    assert portfolio.local_traits(_jpeg(centre))["sharpness_where"] == "center"
    corner = _noise(_flat((128, 128, 128)), (0, 0, w // 3, h // 3))
    assert portfolio.local_traits(_jpeg(corner))["sharpness_where"] == "edge"
    everywhere = _noise(_flat((128, 128, 128)), (0, 0, w, h))
    assert portfolio.local_traits(_jpeg(everywhere))["sharpness_where"] == "even"
    assert set(portfolio.local_traits(_jpeg(everywhere))) == set(portfolio.LOCAL_TRAITS)
