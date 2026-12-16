import json
import base64
from unittest.mock import Mock

import pytest

from ai_review.core.models import CardContext
from ai_review.providers import openai_compatible as api
from ai_review.providers.base import ProviderError


PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
URL = "data:image/png;base64," + PNG


def card(root, src):
    return CardContext(1, 1, 0, "Identify [Image 1]", ("[Image 2]",), supported=True,
                       media_dir=str(root), images=(("question", URL), ("back", src)))


@pytest.mark.parametrize("observations", [None, ["one"], ["one", "two"]])
def test_visual_grade(tmp_path, monkeypatch, observations):
    (tmp_path / "图.png").write_bytes(base64.b64decode(PNG))
    response = dict(rating=3, confidence=0.9, correctness="correct", missing_points=[], incorrect_points=[],
                    explanation="ok", images_understood=True, image_observations=observations)
    request = Mock(return_value=json.dumps(response))
    monkeypatch.setattr(api, "_request", request)
    if observations and len(observations) == 2:
        assert "two" in api.grade({}, card(tmp_path, "图.png"), "answer")["explanation"]
    else:
        with pytest.raises(ProviderError, match="image_model"):
            api.grade({}, card(tmp_path, "图.png"), "answer")
    parts = request.call_args.args[1][-1]["content"]
    assert [part["image_url"]["url"] for part in parts if part["type"] == "image_url"] == [URL, URL]


@pytest.mark.parametrize("src", ["../file.png", "https://example.com/a.png", "absent.png", "C:/file.jpg", "data:image/png;base64,broken"])
def test_refuse_partial_image_request(tmp_path, monkeypatch, src):
    request = Mock()
    monkeypatch.setattr(api, "_request", request)
    with pytest.raises(ProviderError, match="image_read"):
        api.grade({}, card(tmp_path, src), "answer")
    request.assert_not_called()


def test_bmp_with_png_extension_preserves_pixels(tmp_path):
    qt = pytest.importorskip("PyQt6.QtGui")
    from ai_review.providers.vision import _read, MAX_BYTES
    path = tmp_path / "photo.png"
    image = qt.QImage(3, 2, qt.QImage.Format.Format_RGB32)
    image.fill(0xff123456)
    assert image.save(str(path), "BMP")
    original = path.read_bytes()
    size, url = _read(path.name, tmp_path, MAX_BYTES)
    assert url.startswith("data:image/png;base64,")
    decoded = base64.b64decode(url.split(",")[1])
    assert len(decoded) == size and qt.QImage.fromData(decoded) == image
    assert path.read_bytes() == original
