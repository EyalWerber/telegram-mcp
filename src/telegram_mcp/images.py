"""Turning a downloaded photo into something worth sending to a model.

Anything longer than MAX_EDGE on its long side is scaled down before Claude
sees it anyway, so sending more pixels only costs tokens. The untouched bytes
are kept on disk for the times the fine print matters.
"""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

MAX_EDGE = 1568
JPEG_QUALITY = 85


def downscale(data: bytes, max_edge: int = MAX_EDGE) -> bytes:
    """Return `data` as JPEG, with its long edge no greater than `max_edge`."""
    image = Image.open(io.BytesIO(data))
    if image.mode != "RGB":
        image = image.convert("RGB")
    if max(image.size) > max_edge:
        image.thumbnail((max_edge, max_edge), Image.LANCZOS)
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=JPEG_QUALITY)
    return out.getvalue()


def save_original(data: bytes, image_dir: Path, message_id: int, suffix: str = ".jpg") -> Path:
    """Write the untouched bytes to `<image_dir>/<message_id><suffix>`."""
    image_dir = Path(image_dir)
    image_dir.mkdir(parents=True, exist_ok=True)
    path = (image_dir / f"{message_id}{suffix}").resolve()
    path.write_bytes(data)
    return path
