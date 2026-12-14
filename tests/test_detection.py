from subprocess import run

import numpy as np
import pytest

from fastvideosplitter.analysis import Settings, analyze, measure


@pytest.mark.parametrize("rate,frames", [(30, 11), (25, 14)])
def test_compressed_loop(tmp_path, rate, frames):
    path = tmp_path / "repeated.mp4"
    run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size=640x360:rate={rate}:duration=1",
            "-vf",
            f"loop=loop=10:size={frames}:start=0",
            "-frames:v",
            str(frames * 10),
            "-c:v",
            "libx264",
            "-crf",
            "24",
            path,
        ],
        check=True,
    )
    result = analyze(path, Settings())
    assert result.loop.period == pytest.approx(frames / rate)
    assert result.loop.count == pytest.approx(10, abs=0.02)


def test_noise_and_motion():
    rng = np.random.default_rng(7)
    rgb = rng.integers(110, 115, size=(144, 16, 16, 3), dtype=np.uint8)
    assert measure(rgb, 6, Settings(fps=24)).labels == ["Still"]
    rgb[:, 3:5, 2:4, :] += np.arange(144, dtype=np.uint8)[:, None, None, None]
    assert measure(rgb, 6, Settings(fps=24)).labels == ["Limited motion"]


def test_slides_with_moving_sticker():
    rgb = np.empty((144, 16, 16, 3), dtype=np.uint8)
    rgb[:48] = 45
    rgb[48:96] = 105
    rgb[96:] = 175
    rgb[::2, :3, :3] = 225
    result = measure(rgb, 6, Settings(fps=24))
    assert result.labels == ["Slideshow"]
    assert result.boundaries() == [0, 2, 4, 6]
