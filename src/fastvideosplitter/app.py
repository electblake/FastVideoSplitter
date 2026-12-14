"""FastVideoSplitter desktop application."""

import sys
from pathlib import Path

import qt_themes
from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .analysis import analyze
from .editor import Clip
from .preview import Preview, Timeline
from .settings import Preferences, detection, profile

FORMATS = {".mp4", ".mov", ".avi", ".mkv", ".webm"}
ROLE = Qt.UserRole


class Batch(QThread):
    scanned = Signal(object, object)
    progress = Signal(int, str)

    def __init__(self, jobs, settings, parent):
        super().__init__(parent)
        self.jobs = jobs
        self.settings = settings

    def run(self):
        for i, job in enumerate(self.jobs):
            if self.isInterruptionRequested():
                break
            if self.settings is not None:
                self.scanned.emit(job, analyze(job.path, self.settings))
                self.progress.emit(i + 1, job.path.name)
            else:
                job.render()
                self.progress.emit(i + 1, str(job.target))


class Row(QTreeWidgetItem):
    def __lt__(self, other):
        col = self.treeWidget().sortColumn()
        return self.data(col, ROLE) < other.data(col, ROLE)


def button(layout, label, slot):
    b = QPushButton(label)
    b.clicked.connect(slot)
    layout.addWidget(b)
    return b


def line(layout):
    row = QHBoxLayout()
    layout.addLayout(row)
    return row


def tree(layout, headers):
    view = QTreeWidget()
    view.setRootIsDecorated(False)
    view.setHeaderLabels(headers)
    view.setAlternatingRowColors(True)
    view.setStyleSheet(
        "QTreeWidget::item:selected { background: #235b85; color: white; }"
    )
    view.setSelectionMode(QAbstractItemView.SingleSelection)
    view.header().setStretchLastSection(False)
    view.header().setSectionResizeMode(QHeaderView.ResizeToContents)
    layout.addWidget(view, 1)
    return view


class Window(QMainWindow):
    def __init__(self, settings):
        super().__init__()
        self.setWindowTitle("FastVideoSplitter")
        self.setAcceptDrops(True)
        self.resize(1440, 850)
        self.settings = settings
        self.rows = {}
        self.clip = None
        self.batch = None
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.file_menu = self.menuBar().addMenu("&File")
        self.view_menu = self.menuBar().addMenu("&View")
        self.make_files()
        self.make_preview()
        self.make_editor()
        self.file_menu.addAction("Add videos…", "Ctrl+O", self.open_files)
        self.file_menu.addAction("Add folder…", self.open_folder)
        self.file_menu.addAction("Clear list", self.clear_files)
        self.file_menu.addSeparator()
        self.file_menu.addAction("Exit", self.close)
        self.menuBar().addAction(
            "Detection settings…", lambda: Preferences(self).exec()
        )
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(190)
        self.statusBar().addPermanentWidget(self.progress)
        self.progress.hide()
        self.statusBar().showMessage("Drop videos or folders here to begin")
        self.resizeDocks([self.left, self.right], [370, 300], Qt.Horizontal)
        if settings.contains("geometry"):
            self.restoreGeometry(settings.value("geometry"))
            self.restoreState(settings.value("layout"))
        self.select_file()
        self.update_actions()

    def dock(self, name, area):
        dock = QDockWidget(name, self)
        dock.setObjectName(name)
        body = QWidget()
        layout = QVBoxLayout(body)
        dock.setWidget(body)
        self.addDockWidget(area, dock)
        self.view_menu.addAction(dock.toggleViewAction())
        return dock, layout

    def make_files(self):
        self.left, layout = self.dock("Files", Qt.LeftDockWidgetArea)
        row = line(layout)
        button(row, "Add videos…", self.open_files)
        button(row, "Add folder…", self.open_folder)
        self.filter = QComboBox()
        self.filter.addItems(
            [
                "All videos",
                "Flagged",
                "Unanalyzed",
                "Still",
                "Animated overlay",
                "Slideshow",
                "Short loop",
                "Limited motion",
                "Continuous",
            ]
        )
        self.filter.currentIndexChanged.connect(self.filter_files)
        layout.addWidget(self.filter)
        self.files = tree(
            layout, ["Video", "Classification", "Length", "Unique", "Static", "Cycles"]
        )
        self.files.header().setSectionResizeMode(0, QHeaderView.Interactive)
        self.files.setColumnWidth(0, 155)
        self.files.setSortingEnabled(True)
        self.files.sortByColumn(0, Qt.AscendingOrder)
        self.files.currentItemChanged.connect(self.select_file)
        self.files.itemChanged.connect(self.flag)
        row = line(layout)
        self.scan = button(
            row,
            "Analyze all",
            lambda: self.scan_clips([pair[0] for pair in self.rows.values()]),
        )
        self.rescan = button(
            row, "Analyze current", lambda: self.scan_clips([self.clip])
        )
        self.stop = button(
            layout, "Stop after current file", lambda: self.batch.requestInterruption()
        )
        self.stop.hide()
        self.export_all = button(
            layout, "Export visible videos…", lambda: self.export(True, False)
        )
        self.export_all.setToolTip(
            "Export checked segments of all analyzed files in this filter"
        )
        layout.addWidget(QLabel("Check a filename to flag it for review."))

    def make_preview(self):
        body = QWidget()
        self.setCentralWidget(body)
        layout = QVBoxLayout(body)
        self.title = QLabel()
        layout.addWidget(self.title)
        self.preview = Preview()
        self.player.setVideoOutput(self.preview.video)
        self.player.mediaStatusChanged.connect(self.loaded)
        layout.addWidget(self.preview, 1)
        row = line(layout)
        self.play = button(row, "Play", self.toggle_play)
        self.play.setShortcut("Space")
        self.time = QLabel()
        row.addWidget(self.time)
        row.addStretch()
        self.heat = QCheckBox("Motion map")
        self.grid = QCheckBox("Grid")
        for c in [self.heat, self.grid]:
            row.addWidget(c)
            c.toggled.connect(self.overlay)
        self.legend = QLabel(
            '<font color="#51bdaa">Activity</font>   ·   <font color="#a389eb">Repetition</font>   ·   <font color="#479bd6">Keep</font>   ·   Exclude'
        )
        layout.addWidget(self.legend)
        self.timeline = Timeline()
        layout.addWidget(self.timeline)
        self.timeline.seek.connect(self.seek)
        self.player.positionChanged.connect(self.position)
        self.player.playbackStateChanged.connect(
            lambda state: self.play.setText(
                "Pause" if state == QMediaPlayer.PlayingState else "Play"
            )
        )

    def make_editor(self):
        self.right, layout = self.dock("Analysis and segments", Qt.RightDockWidgetArea)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setMinimumHeight(95)
        layout.addWidget(self.summary)
        self.cycle = button(layout, "Keep one loop", lambda: self.edit("keep_cycle"))
        self.dedupe = button(
            layout, "Remove repeats", lambda: self.edit("remove_repeats")
        )
        self.parts = tree(layout, ["Keep", "Start (s)", "End (s)"])
        self.parts.header().setSectionResizeMode(QHeaderView.Stretch)
        self.parts.currentItemChanged.connect(self.choose_part)
        self.parts.itemChanged.connect(self.check_part)
        row = line(layout)
        self.start = QDoubleSpinBox()
        self.end = QDoubleSpinBox()
        for box in [self.start, self.end]:
            box.setDecimals(4)
            box.setSingleStep(0.01)
            row.addWidget(box)
        self.trim = button(layout, "Trim to range", self.trim_part)
        row = line(layout)
        self.split = button(row, "Split here", self.split_here)
        self.merge = button(row, "Merge next", lambda: self.edit("merge", self.index()))
        self.reset = button(
            layout, "Reset to detected segments", lambda: self.edit("reset")
        )
        self.export_video = button(
            layout, "Export kept segments…", lambda: self.export(False, False)
        )
        self.export_png = button(
            layout, "Extract stills…", lambda: self.export(False, True)
        )
        self.start.valueChanged.connect(self.update_actions)
        self.end.valueChanged.connect(self.update_actions)

    def open_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Add videos", "", "Videos (*.mp4 *.mov *.avi *.mkv *.webm)"
        )
        self.add_paths(paths)

    def open_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Add folder")
        if folder:
            self.add_paths([folder])

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.add_paths([url.toLocalFile() for url in event.mimeData().urls()])
        event.acceptProposedAction()

    def add_paths(self, paths):
        self.filter.setCurrentIndex(0)
        for path in map(Path, paths):
            for f in sorted(path.iterdir()) if path.is_dir() else [path]:
                path_key = f.resolve()
                if f.suffix.lower() in FORMATS and path_key not in self.rows:
                    clip = Clip(path_key)
                    item = Row()
                    self.rows[path_key] = (clip, item)
                    item.setToolTip(0, str(path_key))
                    item.setCheckState(0, Qt.Unchecked)
                    self.fill_row(clip)
                    self.files.addTopLevelItem(item)
        if self.rows and self.clip is None:
            self.files.setCurrentItem(self.files.topLevelItem(0))
        self.update_actions()

    def clear_files(self):
        self.files.clear()
        self.rows.clear()
        self.update_actions()

    def fill_row(self, clip):
        item = self.rows[clip.path][1]
        r = clip.result
        item.setData(0, ROLE, str(clip.path))
        item.setText(0, clip.path.name)
        label = " · ".join(r.labels) if r else "Unanalyzed"
        item.setData(1, ROLE, label)
        item.setText(1, label)
        values = (
            [r.duration, r.unique, r.stationary, r.loop.count if r.loop else None]
            if r
            else [None] * 4
        )
        for i, (value, fmt) in enumerate(zip(values, [".2f", ".2f", ".1f", ".1f"]), 2):
            item.setData(i, ROLE, -1 if value is None else float(value))
            item.setText(
                i,
                "—" if value is None else format(value, fmt) + ("%" if i == 4 else ""),
            )
        item.setToolTip(1, label)

    def flag(self, item, col):
        if col == 0:
            clip = self.rows[Path(item.data(0, ROLE))][0]
            clip.flagged = item.checkState(0) == Qt.Checked
            self.filter_files()

    def filter_files(self):
        name = self.filter.currentText()
        for clip, item in self.rows.values():
            visible = (
                name == "All videos"
                or (name == "Flagged" and clip.flagged)
                or (name == "Unanalyzed" and not clip.result)
                or (clip.result is not None and name in clip.result.labels)
            )
            item.setHidden(not visible)
        current = self.files.currentItem()
        if current is None or current.isHidden():
            self.files.setCurrentItem(
                next(
                    (item for _, item in self.rows.values() if not item.isHidden()),
                    None,
                )
            )
        self.update_actions()

    def select_file(self, *args):
        self.player.stop()
        item = self.files.currentItem()
        self.parts.clear()
        self.clip = self.rows[Path(item.data(0, ROLE))][0] if item else None
        self.player.setSource(
            QUrl.fromLocalFile(str(self.clip.path)) if self.clip else QUrl()
        )
        self.title.setText(
            self.clip.path.name if self.clip else "Add videos to start reviewing"
        )
        self.show_result()
        self.position(0)

    def show_result(self):
        r = self.clip.result if self.clip else None
        self.preview.heat = r.heat if r else None
        self.preview.viewport().update()
        self.timeline.clear()
        self.timeline.setEnabled(bool(r))
        if r:
            lines = [
                " · ".join(r.labels),
                f"{r.duration:.3f} s   •   {r.stationary:.1f}% stationary tiles",
            ]
            if r.unique is not None:
                lines.append(f"Estimated unique duration   {r.unique:.3f} s")
            if r.loop:
                l = r.loop
                lines.extend(
                    [
                        f"{l.period:.3f} s × {l.count:.1f} cycles   •   {l.score:.1%} match",
                        f"Repeats from {l.start:.3f} to {l.end:.3f} s",
                    ]
                )
            self.summary.setText("\n".join(lines))
        else:
            self.summary.setText("Analyze a video to see motion and repetition.")
        self.rebuild(0, True)

    def overlay(self):
        self.preview.show_heat = self.heat.isChecked()
        self.preview.grid = self.grid.isChecked()
        self.preview.viewport().update()

    def loaded(self, status):
        if (
            status == QMediaPlayer.LoadedMedia
            and self.player.playbackState() == QMediaPlayer.StoppedState
        ):
            self.player.pause()

    def toggle_play(self):
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def position(self, ms):
        self.time.setText(f"{ms / 1000:.3f} s")
        self.timeline.cursor.setValue(ms / 1000)
        if self.index() >= 0:
            t = ms / 1000
            part = self.clip.parts[self.index()]
            if (
                self.player.playbackState() == QMediaPlayer.PlayingState
                and not part.start <= t < part.end
            ):
                self.select_at(t)
                part = self.clip.parts[self.index()]
            self.split.setEnabled(part.start < t < part.end)

    def seek(self, t):
        self.player.setPosition(round(t * 1000))
        self.select_at(t)

    def select_at(self, t):
        if self.clip and self.clip.result:
            for i, p in enumerate(self.clip.parts):
                if p.start <= t < p.end and i != self.index():
                    self.parts.blockSignals(True)
                    self.parts.setCurrentItem(self.parts.topLevelItem(i))
                    self.parts.blockSignals(False)
                    self.sync_part()
                    break

    def index(self):
        return self.parts.indexOfTopLevelItem(self.parts.currentItem())

    def rebuild(self, i, fit=False):
        self.parts.blockSignals(True)
        self.parts.clear()
        if self.clip and self.clip.result:
            for j, p in enumerate(self.clip.parts):
                item = QTreeWidgetItem([str(j + 1), f"{p.start:.4f}", f"{p.end:.4f}"])
                item.setCheckState(0, Qt.Checked if p.keep else Qt.Unchecked)
                self.parts.addTopLevelItem(item)
            self.parts.setCurrentItem(self.parts.topLevelItem(i))
            self.timeline.display(self.clip, i, fit)
            self.sync_part()
        self.parts.blockSignals(False)
        self.update_actions()

    def sync_part(self):
        part = self.clip.parts[self.index()]
        for box, value in [(self.start, part.start), (self.end, part.end)]:
            box.setRange(part.start, part.end)
            box.setValue(value)
        self.timeline.highlight(part)
        self.update_actions()

    def choose_part(self, item):
        if item:
            self.sync_part()
            self.player.setPosition(round(self.clip.parts[self.index()].start * 1000))

    def check_part(self, item):
        self.clip.parts[self.parts.indexOfTopLevelItem(item)].keep = (
            item.checkState(0) == Qt.Checked
        )
        self.timeline.display(self.clip, self.index())
        self.update_actions()

    def edit(self, name, *args):
        previous = self.index()
        getattr(self.clip, name)(*args)
        self.rebuild(
            next(i for i, p in enumerate(self.clip.parts) if p.keep)
            if name == "keep_cycle"
            else previous
            if name == "merge"
            else 0
        )
        self.player.setPosition(round(self.clip.parts[self.index()].start * 1000))

    def trim_part(self):
        i = self.index()
        p = self.clip.parts[i]
        start = (
            p.start
            if self.start.value() == self.start.minimum()
            else self.start.value()
        )
        end = p.end if self.end.value() == self.end.maximum() else self.end.value()
        self.clip.trim(i, start, end)
        self.rebuild(i + int(start > p.start))

    def split_here(self):
        i = self.index()
        self.clip.split(i, self.player.position() / 1000)
        self.rebuild(i + 1)

    def update_actions(self):
        busy = self.batch is not None
        selected = self.clip is not None
        ready = selected and self.clip.result is not None and self.index() >= 0
        self.play.setEnabled(selected)
        self.scan.setEnabled(bool(self.rows) and not busy)
        self.rescan.setEnabled(selected and not busy)
        self.file_menu.setEnabled(not busy)
        self.export_all.setEnabled(
            not busy
            and any(
                not item.isHidden() and any(p.keep for p in c.parts)
                for c, item in self.rows.values()
            )
        )
        self.stop.setVisible(busy)
        self.cycle.setEnabled(ready and bool(self.clip.result.loop))
        self.dedupe.setEnabled(self.cycle.isEnabled())
        self.reset.setEnabled(ready)
        self.export_video.setEnabled(
            ready and not busy and any(p.keep for p in self.clip.parts)
        )
        self.export_png.setEnabled(self.export_video.isEnabled())
        self.merge.setEnabled(ready and self.index() + 1 < len(self.clip.parts))
        self.trim.setEnabled(ready and self.start.value() < self.end.value())
        self.start.setEnabled(ready)
        self.end.setEnabled(ready)
        p = self.clip.parts[self.index()] if ready else None
        self.split.setEnabled(ready and p.start < self.player.position() / 1000 < p.end)

    def scan_clips(self, clips):
        if (
            any(c.result for c in clips)
            and QMessageBox.question(
                self,
                "Analyze again",
                "Replace existing segments and edits for these videos?",
            )
            != QMessageBox.Yes
        ):
            return
        self.begin(clips, detection(self.settings))

    def export(self, all_visible, stills):
        folder = QFileDialog.getExistingDirectory(self, "Export kept segments")
        if folder:
            clips = (
                [c for c, item in self.rows.values() if not item.isHidden()]
                if all_visible
                else [self.clip]
            )
            jobs = [job for c in clips for job in c.outputs(Path(folder), stills)]
            self.begin(jobs, None)

    def begin(self, jobs, settings):
        self.progress.setRange(0, len(jobs))
        self.progress.setValue(0)
        self.progress.show()
        self.statusBar().showMessage("Analyzing…" if settings else "Exporting…")
        self.batch = Batch(jobs, settings, self)
        self.batch.scanned.connect(self.scanned)
        self.batch.progress.connect(self.report)
        self.batch.finished.connect(self.finished)
        self.update_actions()
        self.batch.start()

    def report(self, index, name):
        self.progress.setValue(index)
        self.statusBar().showMessage(f"{index} / {self.progress.maximum()}   {name}")

    def scanned(self, clip, result):
        clip.result = result
        clip.reset()
        self.fill_row(clip)
        self.filter_files()
        if self.clip is clip:
            self.show_result()

    def finished(self):
        self.batch.deleteLater()
        self.batch = None
        self.progress.hide()
        self.update_actions()

    def closeEvent(self, event):
        if self.batch:
            self.batch.requestInterruption()
            self.batch.wait()
        self.player.stop()
        self.player.setSource(QUrl())
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("layout", self.saveState())
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("FastVideoSplitter")
    settings = profile()
    qt_themes.set_theme(qt_themes.get_themes()[settings.value("theme", "github_dark")])
    window = Window(settings)
    window.show()
    window.add_paths(sys.argv[1:])
    sys.exit(app.exec())
