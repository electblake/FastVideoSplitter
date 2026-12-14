from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from subprocess import CREATE_NO_WINDOW, run

from .analysis import Analysis


@dataclass
class Segment:
    start: float
    end: float
    keep: bool = True


@dataclass
class Clip:
    path: Path
    result: Analysis | None = None
    parts: list[Segment] = field(default_factory=list)
    flagged: bool = False

    def reset(self):
        self.parts = [Segment(a, b) for a, b in pairwise(self.result.boundaries())]

    def keep_cycle(self):
        loop = self.result.loop
        self.parts = [
            Segment(a, b, a == loop.start)
            for a, b in pairwise(
                sorted(
                    {
                        0.0,
                        loop.start,
                        min(loop.start + loop.period, self.result.duration),
                        self.result.duration,
                    }
                )
            )
        ]

    def remove_repeats(self):
        loop = self.result.loop
        stop = min(loop.start + loop.period, loop.end)
        self.parts = [
            Segment(a, b, a < stop or a >= loop.end)
            for a, b in pairwise(
                sorted({0.0, loop.start, stop, loop.end, self.result.duration})
            )
        ]

    def split(self, i, position):
        part = self.parts[i]
        self.parts[i : i + 1] = [
            Segment(part.start, position, part.keep),
            Segment(position, part.end, part.keep),
        ]

    def merge(self, i):
        self.parts[i].end = self.parts.pop(i + 1).end

    def trim(self, i, start, end):
        part = self.parts[i]
        replacement = [Segment(start, end, part.keep)]
        if part.start < start:
            replacement.insert(0, Segment(part.start, start, False))
        if end < part.end:
            replacement.append(Segment(end, part.end, False))
        self.parts[i : i + 1] = replacement

    def outputs(self, folder, stills):
        for i, part in enumerate(self.parts, 1):
            if part.keep:
                suffix = ".png" if stills else ".mp4"
                yield Export(
                    self.path,
                    folder / f"{self.path.stem}_SPLIT_{i:03d}{suffix}",
                    part.start,
                    part.end,
                )


@dataclass(frozen=True)
class Export:
    source: Path
    target: Path
    start: float
    end: float

    def render(self):
        image = self.target.suffix == ".png"
        seek = (self.start + self.end) / 2 if image else self.start
        args = [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-n",
            "-ss",
            str(seek),
            "-i",
            self.source,
            "-map",
            "0:v:0",
        ]
        if image:
            args += ["-frames:v", "1", "-update", "1"]
        else:
            args += [
                "-t",
                str(self.end - self.start),
                "-map",
                "0:a?",
                "-c:v",
                "libx264",
                "-crf",
                "17",
                "-preset",
                "fast",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
            ]
        run([*args, self.target], check=True, creationflags=CREATE_NO_WINDOW)
