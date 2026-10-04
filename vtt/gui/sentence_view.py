"""Word-flow view: sentences are colored, dividers between them can be dragged at word granularity."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ..models import Word

PALETTE = ["#dbeafe", "#fde68a", "#d1fae5", "#fce7f3", "#e9d5ff", "#fed7aa"]
PAD_X, ROW_H, GAP, MARGIN = 6, 30, 2, 10
GRAB = 8  # px around a divider that grabs it


class SentenceView(QWidget):
    breaksChanged = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.words: list[Word] = []
        self.breaks: list[int] = [0]  # sorted sentence-start indices, always contains 0
        self._rects: list[QRect] = []
        self._drag: int | None = None  # index of the break currently dragged
        self.setMouseTracking(True)
        self.setMinimumHeight(ROW_H + 2 * MARGIN)

    # ---- data ----
    def set_data(self, words: list[Word], breaks: list[int]) -> None:
        self.words = words
        self.breaks = sorted({0, *[b for b in breaks if 0 < b < len(words)]})
        self._relayout()
        self.update()

    def _emit(self) -> None:
        self.breaksChanged.emit(list(self.breaks))

    # ---- layout ----
    def _relayout(self) -> None:
        fm = QFontMetrics(self.font())
        x, y = MARGIN, MARGIN
        maxw = max(self.width(), 200) - MARGIN
        self._rects = []
        for w in self.words:
            ww = fm.horizontalAdvance(w.text.strip()) + 2 * PAD_X
            if x + ww > maxw and x > MARGIN:
                x, y = MARGIN, y + ROW_H + 6
            self._rects.append(QRect(x, y, ww, ROW_H))
            x += ww + GAP
        self.setMinimumHeight(y + ROW_H + MARGIN)

    def resizeEvent(self, e):
        self._relayout()
        super().resizeEvent(e)

    # ---- painting ----
    def _sentence_of(self, idx: int) -> int:
        lo, hi = 0, len(self.breaks) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.breaks[mid] <= idx:
                lo = mid
            else:
                hi = mid - 1
        return lo

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#ffffff"))
        for i, (w, r) in enumerate(zip(self.words, self._rects)):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(PALETTE[self._sentence_of(i) % len(PALETTE)]))
            p.drawRoundedRect(r, 3, 3)
            p.setPen(QColor("#111827"))
            p.drawText(r, Qt.AlignCenter, w.text.strip())
        for bi, b in enumerate(self.breaks):
            if b == 0:
                continue
            r = self._rects[b]
            active = self._drag == bi
            p.setPen(QPen(QColor("#dc2626" if active else "#374151"), 4 if active else 3))
            p.drawLine(QPointF(r.left() - GAP / 2 - 1, r.top() - 3), QPointF(r.left() - GAP / 2 - 1, r.bottom() + 3))

    # ---- hit testing ----
    def _nearest_boundary(self, pos) -> int:
        best, bd = 0, 1e18
        for i, r in enumerate(self._rects):
            d = (r.left() - pos.x()) ** 2 + (r.center().y() - pos.y()) ** 2
            if d < bd:
                best, bd = i, d
        return best

    def _divider_at(self, pos) -> int | None:
        for bi, b in enumerate(self.breaks):
            if b == 0:
                continue
            r = self._rects[b]
            if abs(pos.x() - (r.left() - GAP / 2)) <= GRAB and r.top() - 4 <= pos.y() <= r.bottom() + 4:
                return bi
        return None

    def _word_at(self, pos) -> int | None:
        for i, r in enumerate(self._rects):
            if r.contains(pos):
                return i
        return None

    # ---- mouse ----
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = self._divider_at(e.position().toPoint())
            self.update()

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        if self._drag is None:
            self.setCursor(Qt.SplitHCursor if self._divider_at(pos) is not None else Qt.ArrowCursor)
            i = self._word_at(pos)
            if i is not None:
                w = self.words[i]
                spk = f"  说话人{w.speaker}" if w.speaker is not None else ""
                self.setToolTip(f"#{w.id}  {w.start:.2f}s – {w.end:.2f}s{spk}")
            return
        bi = self._drag
        lo = self.breaks[bi - 1] + 1  # each sentence keeps at least one word
        hi = (self.breaks[bi + 1] if bi + 1 < len(self.breaks) else len(self.words)) - 1
        j = min(max(self._nearest_boundary(pos), lo), hi)
        if j != self.breaks[bi]:
            self.breaks[bi] = j
            self.update()

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self._drag = None
            self.update()
            self._emit()

    def mouseDoubleClickEvent(self, e):
        """Double-click a word: start a new sentence there. Double-click a divider: remove it."""
        pos = e.position().toPoint()
        bi = self._divider_at(pos)
        if bi is not None:
            del self.breaks[bi]
        else:
            i = self._word_at(pos)
            if i is None or i == 0 or i in self.breaks:
                return
            self.breaks = sorted([*self.breaks, i])
        self._drag = None
        self.update()
        self._emit()
