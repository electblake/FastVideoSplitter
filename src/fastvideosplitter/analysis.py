"""Temporal analysis of area-averaged RGB tiles. Times in seconds."""

import json
from dataclasses import dataclass, replace
from fractions import Fraction
from itertools import pairwise
from pathlib import Path
from subprocess import CREATE_NO_WINDOW, check_output

import numpy as np


@dataclass(frozen=True)
class Settings:
    fps: int = 60
    grid: int = 16
    noise: int = 8
    still_seconds: float = 0.4
    overlay_percent: int = 15
    min_period: float = 0.2
    max_period: float = 3.0
    cycles: int = 3
    similarity: int = 90


@dataclass(frozen=True)
class Loop:
    start: float
    end: float
    period: float
    score: float

    @property
    def count(self):
        return (self.end - self.start) / self.period


@dataclass
class Analysis:
    duration: float
    labels: list[str]
    heat: np.ndarray
    activity: np.ndarray
    fps: float
    holds: list[tuple[float, float]]
    loop: Loop | None

    @property
    def stationary(self):
        return 100 * (1 - np.count_nonzero(self.heat) / self.heat.size)

    @property
    def unique(self):
        if self.loop:
            return self.duration - (self.loop.end - self.loop.start) + self.loop.period
        if "Still" in self.labels or "Slideshow" in self.labels:
            return None
        return self.duration

    def boundaries(self):
        points = {0.0, self.duration}
        if self.loop:
            loop = self.loop
            points.update(
                loop.start + i * loop.period
                for i in range(int(np.ceil(loop.count)))
                if loop.start + i * loop.period < loop.end - 0.0001
            )
            points.add(loop.end)
        else:
            for a, b in self.holds:
                points.update((a, b))
        return sorted(points)


def runs(mask):
    edges = np.flatnonzero(np.diff(mask.astype(np.int8), prepend=0, append=0))
    return edges.reshape(-1, 2)


def sums(values, window):
    total = np.cumsum(values, dtype=np.float64)
    return total[window - 1 :] - np.r_[0.0, total[:-window]]


def find_loop(tiles, settings):
    # Look for sustained matches at a lag. A match must also contain
    # motion inside each period, so still holds cannot vote for a loop.
    n = len(tiles)
    fps = settings.fps
    best = None
    best_length = 0
    limit = min(int(settings.max_period * fps), n // settings.cycles)

    def distance(shift):
        delta = np.abs(tiles[shift:] - tiles[:-shift])
        delta -= settings.noise / 2
        np.maximum(delta, 0, out=delta)
        return delta.mean(axis=1)

    # Reuse previously measured shorter lags as contrast references.
    distances = {}
    for lag in range(max(2, int(np.ceil(settings.min_period * fps))), limit + 1):
        # Ignore small codec fluctuations and compare energy to motion
        # within the cycle. Cache one scalar per time step per lag.
        half = lag // 2
        quarter = max(1, lag // 4)
        for shift in (quarter, half, lag):
            if shift not in distances:
                distances[shift] = distance(shift)
        errors = distances[lag]
        contrast = np.maximum(distances[half], distances[quarter][: n - half])
        window = lag * (settings.cycles - 1)
        energy = sums(contrast[: len(errors)], window)
        mismatch = sums(errors, window)
        good = (energy > 0) & (mismatch <= energy * (1 - settings.similarity / 100))
        for a, b in runs(good):
            end = int(b - 1 + window + lag)
            # A sliding window can absorb isolated frames from an intro or
            # outro. Anchor both ends on actual matching samples.
            edge_limit = contrast[a : end - lag].mean() * (
                1 - settings.similarity / 100
            )
            matches = np.flatnonzero(errors[a : end - lag] <= edge_limit)
            if not len(matches):
                continue
            end = int(a + matches[-1] + lag + 1)
            a = int(a + matches[0])
            length = end - a
            if length <= best_length or length < window + lag:
                continue
            cycles = tiles[a : a + (length // lag) * lag].reshape(
                -1, lag, tiles.shape[1]
            )
            if not np.all(np.ptp(cycles, axis=1).max(axis=1) > settings.noise):
                continue
            reference = contrast[a : end - lag].sum()
            if reference == 0:
                continue
            score = 1 - errors[a : end - lag].sum() / reference
            if score >= settings.similarity / 100:
                best_length = length
                best = Loop(float(a / fps), end / fps, lag / fps, float(score))
                if length == n:
                    return best
    return best


def measure(rgb, duration, s):
    n = len(rgb)
    tiles = rgb.reshape(n, -1, 3).astype(np.float32)
    change = np.abs(np.diff(tiles, axis=0)).max(axis=2)
    activity = np.r_[0.0, (change > s.noise).mean(axis=1) * 100]
    amplitude = np.ptp(tiles, axis=0).max(axis=1)
    active = amplitude > s.noise
    heat = np.where(active, amplitude, 0).reshape(s.grid, s.grid)
    # Split at large jumps, then measure spatial extent within each hold.
    jumps = np.flatnonzero((change > s.noise).mean(axis=1) > 0.25) + 1
    holds = []
    for a, b in runs(activity[1:] == 0):
        if (b + 1 - a) / s.fps >= s.still_seconds and np.ptp(
            tiles[a : b + 1], axis=0
        ).max() <= s.noise:
            holds.append(
                (float(a / s.fps), duration if b + 1 == n else float((b + 1) / s.fps))
            )
    if not active.any():
        return Analysis(duration, ["Still"], heat, activity, s.fps, holds, None)
    loop = find_loop(tiles[:, active].reshape(n, -1), s)
    labels = []
    # A small animated sticker can continue across several slides. Measure
    # variation inside each slide independently of the background changes.
    if len(jumps):
        cuts = np.r_[0, jumps, n]
        slides = []
        for a, b in pairwise(cuts):
            if (b - a) / s.fps < s.still_seconds:
                continue
            moving = np.ptp(tiles[a:b], axis=0).max(axis=1) > s.noise
            if moving.mean() * 100 <= s.overlay_percent:
                slides.append(
                    (float(a / s.fps), duration if b == n else float(b / s.fps))
                )
        if len(slides) == len(cuts) - 1:
            holds = slides
    if (
        len(holds) >= 2
        and len(jumps)
        and sum(b - a for a, b in holds) >= duration * 0.8
    ):
        labels.append("Slideshow")
        # Local animation within a slide must not replace the slide cuts.
        if loop and not any(loop.start < cut / s.fps < loop.end for cut in jumps):
            loop = None
    if active.mean() * 100 <= s.overlay_percent:
        labels.append("Animated overlay" if loop else "Limited motion")
    if loop:
        labels.append("Short loop")
        if loop.end == n / s.fps:
            loop = Loop(loop.start, duration, loop.period, loop.score)
    if not labels:
        labels.append("Continuous")
    return Analysis(duration, labels, heat, activity, s.fps, holds, loop)


def analyze(path: Path, s: Settings):
    info = json.loads(
        check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=avg_frame_rate:format=duration",
                "-of",
                "json",
                path,
            ],
            creationflags=CREATE_NO_WINDOW,
        )
    )
    duration = float(info["format"]["duration"])
    # Keep native cadence so a cycle of, e.g., 11 frames at 30 fps
    # stays exactly 11 samples. Cap work for high frame-rate sources.
    cadence = min(Fraction(info["streams"][0]["avg_frame_rate"]), s.fps)
    raw = check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-threads",
            "2",
            "-i",
            path,
            "-map",
            "0:v:0",
            "-vf",
            f"fps={cadence},scale={s.grid}:{s.grid}:flags=area,format=rgb24",
            "-f",
            "rawvideo",
            "-",
        ],
        creationflags=CREATE_NO_WINDOW,
    )
    rgb = np.frombuffer(raw, np.uint8).reshape(-1, s.grid, s.grid, 3)
    return measure(rgb, duration, replace(s, fps=float(cadence)))
