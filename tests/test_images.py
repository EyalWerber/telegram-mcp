"""Downscaling and keeping the original."""
import io

from PIL import Image

from telegram_mcp.images import MAX_EDGE, downscale, save_original


def _png(width: int, height: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), "navy").save(buf, format="PNG")
    return buf.getvalue()


def _size(data: bytes) -> tuple[int, int]:
    return Image.open(io.BytesIO(data)).size


def test_an_oversized_image_is_capped_on_its_long_edge():
    assert _size(downscale(_png(2360, 1640))) == (MAX_EDGE, 1090)


def test_a_tall_image_is_capped_on_its_height():
    assert _size(downscale(_png(1000, 3000))) == (523, MAX_EDGE)


def test_a_small_image_is_left_at_its_own_size():
    assert _size(downscale(_png(800, 600))) == (800, 600)


def test_the_result_is_always_jpeg():
    assert Image.open(io.BytesIO(downscale(_png(800, 600)))).format == "JPEG"


def test_an_image_with_alpha_survives_the_jpeg_conversion():
    buf = io.BytesIO()
    Image.new("RGBA", (900, 700), (10, 20, 30, 128)).save(buf, format="PNG")
    assert _size(downscale(buf.getvalue())) == (900, 700)


def test_the_original_is_written_untouched(tmp_path):
    raw = _png(2360, 1640)
    path = save_original(raw, tmp_path / "images", 4321)
    assert path == (tmp_path / "images" / "4321.jpg").resolve()
    assert path.read_bytes() == raw


def test_the_image_directory_is_created_on_demand(tmp_path):
    save_original(_png(10, 10), tmp_path / "deep" / "nested", 1)
    assert (tmp_path / "deep" / "nested").is_dir()
