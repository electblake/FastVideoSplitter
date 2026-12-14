import subprocess
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QSettings, Qt

from fastvideosplitter.analysis import Settings, analyze, measure
from fastvideosplitter.app import Preferences, Window
from fastvideosplitter.editor import Clip, Export

SAMPLES = Path(__file__).parents[1] / "samples"


@pytest.mark.parametrize(
    "name,labels,bounds",
    [
        ("still", ["Still"], [0, 6]),
        ("moving-edge", ["Continuous"], [0, 5, 6]),
        ("slideshow", ["Slideshow"], [0, 2, 4, 6]),
        ("flashing-overlay", ["Animated overlay", "Short loop"], np.arange(13) / 2),
        ("repeating-motion", ["Short loop"], np.arange(13) / 2),
    ],
)
def test_samples(name, labels, bounds):
    r = analyze(SAMPLES / (name + ".mp4"), Settings())
    assert r.labels == labels
    np.testing.assert_allclose(r.boundaries(), bounds)
    if "Short loop" in labels:
        assert r.loop.count == 12
        assert r.unique == 0.5
        assert r.loop.score == 1


def test_partial():
    rng = np.random.default_rng(1)
    rgb = rng.integers(0, 255, (144, 16, 16, 3), dtype=np.uint8)
    rgb[24:120] = np.tile(rgb[24:36], (8, 1, 1, 1))
    r = measure(rgb, 6, Settings(fps=24))
    assert r.loop.period == 0.5
    assert (r.loop.start, r.loop.end) == (1.0, 5.0)
    c = Clip(Path("sample.mp4"), r)
    c.remove_repeats()
    assert [p.keep for p in c.parts] == [True, True, False, True]


def test_export_audio_and_still(tmp_path):
    source = tmp_path / "source.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            SAMPLES / "slideshow.mp4",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=6",
            "-c:v",
            "copy",
            source,
        ],
        check=True,
    )
    for ext in [".mp4", ".png"]:
        target = tmp_path / ("slice" + ext)
        Export(source, target, 2, 2.5).render()
        frame = subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                target,
                "-frames:v",
                "1",
                "-pix_fmt",
                "gray",
                "-f",
                "rawvideo",
                "-",
            ]
        )
        assert 125 < np.mean(np.frombuffer(frame, np.uint8)) < 140
        if ext == ".mp4":
            streams = subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=codec_type,duration",
                    "-of",
                    "csv=p=0",
                    target,
                ],
                text=True,
            )
            assert "video,0.500000" in streams and "audio," in streams


def test_ui(qtbot, tmp_path, monkeypatch):
    w = Window(QSettings(str(tmp_path / "ui.ini"), QSettings.IniFormat))
    qtbot.addWidget(w)
    w.show()
    w.add_paths([SAMPLES, SAMPLES])
    assert len(w.rows) == 5
    w.scan.click()
    qtbot.waitUntil(lambda: w.batch is None, timeout=30000)
    assert all(c.result for c, _ in w.rows.values())
    w.filter.setCurrentText("Short loop")
    assert sum(not i.isHidden() for _, i in w.rows.values()) == 2
    w.heat.click()
    w.grid.click()
    w.play.click()
    qtbot.waitUntil(lambda: w.player.position() > 100, timeout=6000)
    w.play.click()
    w.cycle.click()
    assert len(list(w.clip.outputs(tmp_path, False))) == 1
    w.filter.setCurrentText("Slideshow")
    assert w.parts.topLevelItemCount() == 3
    qtbot.waitUntil(
        lambda: (
            w.player.playbackState() == w.player.PlaybackState.PausedState
            and w.player.isSeekable()
        )
    )
    w.seek(3.0)
    assert w.player.position() == 3000
    assert w.index() == 1
    w.split.click()
    assert w.parts.topLevelItemCount() == 4
    w.merge.click()
    assert w.parts.topLevelItemCount() == 3
    w.parts.setCurrentItem(w.parts.topLevelItem(0))
    w.start.setValue(0.25)
    w.end.setValue(1.75)
    w.trim.click()
    assert len(w.clip.parts) == 5
    w.parts.currentItem().setCheckState(0, Qt.Unchecked)
    assert not w.clip.parts[1].keep
    w.files.currentItem().setCheckState(0, Qt.Checked)
    w.filter.setCurrentText("Flagged")
    assert w.clip.flagged
    w.filter.setCurrentText("Short loop")
    assert len(w.clip.parts) == 2
    w.files.setCurrentItem(w.rows[SAMPLES / "repeating-motion.mp4"][1])
    w.dedupe.click()
    monkeypatch.setattr(
        "fastvideosplitter.app.QFileDialog.getExistingDirectory",
        lambda *_: str(tmp_path),
    )
    w.export_all.click()
    qtbot.waitUntil(lambda: w.batch is None, timeout=15000)
    assert sorted(f.name for f in tmp_path.glob("*.mp4")) == [
        "flashing-overlay_SPLIT_001.mp4",
        "repeating-motion_SPLIT_001.mp4",
    ]
    for output in tmp_path.glob("*.mp4"):
        assert analyze(output, Settings()).duration == 0.5
    w.filter.setCurrentText("Slideshow")
    w.reset.click()
    w.export_png.click()
    qtbot.waitUntil(lambda: w.batch is None, timeout=15000)
    assert len(list(tmp_path.glob("*.png"))) == 3
    dialog = Preferences(w)
    dialog.controls["fps"].setValue(30)
    dialog.accept()
    assert w.settings.value("analysis/fps") == 30
    w.clear_files()
    assert w.clip is None
