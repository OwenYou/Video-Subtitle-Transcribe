"""Word-flow view: sentences are colored, dividers between them can be dragged at word granularity."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QPointF, QRect, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QLineEdit, QWidget

from ..models import Word, delete_word

PALETTE = ["#dbeafe", "#fde68a", "#d1fae5", "#fce7f3", "#e9d5ff", "#fed7aa"]
PAD_X, ROW_H, GAP, MARGIN = 6, 30, 2, 10
GRAB = 8  # px around a divider that grabs it


class _WordEditor(QLineEdit):
    cancelled = Signal()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.cancelled.emit()
        else:
            super().keyPressEvent(e)
            if e.key() in (Qt.Key_Return, Qt.Key_Enter):
                e.accept()  # QLineEdit ignores Enter; keep it from reaching the view and reopening the editor


class SentenceView(QWidget):
    breaksChanged = Signal(list)
    wordsChanged = Signal(list, list)  # (words, breaks) after a word was edited or deleted

    def __init__(self, parent=None):
        super().__init__(parent)
        self.words: list[Word] = []
        self.breaks: list[int] = [0]  # sorted sentence-start indices, always contains 0
        self._rects: list[QRect] = []
        self._drag: int | None = None  # index of the break currently dragged
        self._sel: int | None = None  # selected word index
        self._editor: _WordEditor | None = None
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumHeight(ROW_H + 2 * MARGIN)

    # ---- data ----
    def set_data(self, words: list[Word], breaks: list[int]) -> None:
        self._close_editor()
        self.words = words
        self._sel = None if not words else min(self._sel or 0, len(words) - 1) if self._sel is not None else None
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
            if i == self._sel:
                p.setPen(QPen(QColor("#2563eb"), 2))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(r.adjusted(0, 0, -1, -1), 3, 3)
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
            pos = e.position().toPoint()
            self._drag = self._divider_at(pos)
            self.setFocus()
            if self._drag is None:
                self._sel = self._word_at(pos)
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

    # ---- keyboard: select / delete / edit words ----
    def keyPressEvent(self, e):
        if self._sel is None or not self.words:
            return super().keyPressEvent(e)
        k = e.key()
        if k in (Qt.Key_Delete, Qt.Key_Backspace):
            self._delete(self._sel)
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            self._start_edit()
        elif k in (Qt.Key_Left, Qt.Key_Right):
            self._sel = min(max(self._sel + (1 if k == Qt.Key_Right else -1), 0), len(self.words) - 1)
            self.update()
        else:
            super().keyPressEvent(e)

    def _delete(self, i: int) -> None:
        if len(self.words) <= 1:
            return
        words, breaks = delete_word(self.words, self.breaks, i)
        self._sel = min(i, len(words) - 1)
        self.wordsChanged.emit(words, breaks)

    def _start_edit(self) -> None:
        i = self._sel
        r = self._rects[i]
        color = PALETTE[self._sentence_of(i) % len(PALETTE)]
        ed = _WordEditor(self.words[i].text.strip(), self)
        # in place: same box, font and fill as the block, so only the border tells it is being edited
        ed.setFont(self.font())
        ed.setFrame(False)
        ed.setTextMargins(0, 0, 0, 0)
        ed.setContentsMargins(0, 0, 0, 0)
        ed.setAlignment(Qt.AlignCenter)
        ed.setStyleSheet(f"QLineEdit {{ background: {color}; color: #111827; padding: 0; margin: 0;"
                         " border: 2px solid #2563eb; border-radius: 3px; }")
        fm = QFontMetrics(self.font())

        def fit() -> None:  # grow with the text, anchored at the block's left edge
            ed.setGeometry(r.left(), r.top(), max(r.width(), fm.horizontalAdvance(ed.text()) + 2 * PAD_X), r.height())

        ed.textChanged.connect(fit)
        ed.editingFinished.connect(self._commit_edit)
        ed.cancelled.connect(self._close_editor)
        self._editor = ed
        fit()
        ed.show()
        ed.setFocus()
        ed.selectAll()

    def _close_editor(self) -> None:
        ed, self._editor = self._editor, None
        if ed is not None:
            ed.hide()
            ed.deleteLater()
            self.setFocus()

    def _commit_edit(self) -> None:
        ed = self._editor
        if ed is None or self._sel is None:
            return
        text = ed.text().strip()
        self._close_editor()
        if text == self.words[self._sel].text.strip():
            return
        if not text:
            return self._delete(self._sel)
        words = list(self.words)
        words[self._sel] = replace(words[self._sel], text=text)
        self.wordsChanged.emit(words, list(self.breaks))
