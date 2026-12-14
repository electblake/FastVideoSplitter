import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtMultimediaWidgets import QGraphicsVideoItem
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView


class Preview(QGraphicsView):
    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.video = QGraphicsVideoItem()
        self.scene().addItem(self.video)
        self.setBackgroundBrush(QColor("#101318"))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.video.nativeSizeChanged.connect(self.fit)
        self.heat = None
        self.show_heat = False
        self.grid = False

    def fit(self):
        size = self.video.nativeSize()
        if not size.isEmpty():
            self.video.setSize(size)
            self.setSceneRect(self.video.boundingRect())
            self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def drawForeground(self, painter: QPainter, rect):
        if self.heat is None or not (self.show_heat or self.grid):
            return
        bounds = self.video.boundingRect()
        n = len(self.heat)
        w, h = bounds.width() / n, bounds.height() / n
        if self.show_heat:
            for y, x in zip(*np.nonzero(self.heat)):
                strength = min(1.0, self.heat[y, x] / 100)
                painter.fillRect(
                    QRectF(x * w, y * h, w, h),
                    QColor(255, int(190 - 130 * strength), 48, 125),
                )
        if self.grid:
            painter.setPen(QPen(QColor(255, 255, 255, 90), 0))
            for i in range(n):
                painter.drawLine(i * w, 0.0, i * w, bounds.height())
                painter.drawLine(0.0, i * h, bounds.width(), i * h)


class Timeline(pg.PlotWidget):
    seek = Signal(float)

    def __init__(self):
        super().__init__(background="#141a22")
        self.setMinimumHeight(135)
        self.setMaximumHeight(210)
        self.hideAxis("left")
        self.setLabel("bottom", "Time", units="s")
        self.setMenuEnabled(False)
        self.hideButtons()
        self.setMouseEnabled(x=True, y=False)
        self.scene().sigMouseClicked.connect(self.clicked)
        self.cursor = pg.InfiniteLine(
            pos=0, angle=90, movable=True, pen=pg.mkPen("#ffffff", width=2)
        )
        self.cursor.setZValue(10)
        self.cursor.sigDragged.connect(lambda line: self.seek.emit(line.value()))
        self.duration = 0

    def clicked(self, event):
        if (
            event.button() == Qt.LeftButton
            and self.getViewBox().sceneBoundingRect().contains(event.scenePos())
        ):
            x = self.getViewBox().mapSceneToView(event.scenePos()).x()
            self.seek.emit(min(self.duration, max(0.0, x)))

    def display(self, clip, index, fit=False):
        self.clear()
        result = clip.result
        self.duration = result.duration
        self.setLimits(xMin=0, xMax=self.duration, yMin=0, yMax=1)
        if fit:
            self.setRange(xRange=(0, self.duration), yRange=(0, 1), padding=0)
        self.cursor.setBounds([0, self.duration])
        self.addItem(self.cursor)
        activity = result.activity
        x = np.arange(len(activity)) / result.fps
        self.plot(
            x,
            0.4 + 0.57 * activity / max(1, activity.max()),
            pen="#51d6c2",
            fillLevel=0.4,
            brush="#235154",
        )
        loop = result.loop
        if loop:
            self.addItem(
                pg.BarGraphItem(
                    x0=[loop.start],
                    x1=[loop.end],
                    y0=0.26,
                    height=0.08,
                    brush="#b697ff",
                    pen=None,
                )
            )
        self.addItem(
            pg.BarGraphItem(
                x0=[p.start for p in clip.parts],
                x1=[p.end for p in clip.parts],
                y0=0.02,
                height=0.19,
                brushes=["#337fb3" if p.keep else "#494f5b" for p in clip.parts],
                pen=pg.mkPen("#141a22", width=2),
            )
        )
        self.selection = pg.BarGraphItem(
            x0=[0],
            x1=[0],
            y0=0.02,
            height=0.19,
            brush=None,
            pen=pg.mkPen("white", width=2),
        )
        self.addItem(self.selection)
        self.highlight(clip.parts[index])

    def highlight(self, part):
        self.selection.setOpts(x0=[part.start], x1=[part.end])
