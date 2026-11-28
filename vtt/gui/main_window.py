from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, QTimer, Qt, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QPushButton,
                               QLineEdit, QScrollArea, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from .. import asr, audio, cache, export, glossary, log, segment, translate
from ..project import SUFFIX, Project
from ..config import Settings, load_keys
from ..llm import LLM
from ..models import Word, sentences_from_breaks, speaker_text
from .sentence_view import SentenceView
from .settings_dialog import SettingsDialog


class KeepTextDelegate(QStyledItemDelegate):
    """Open the cell editor with the caret at the end of the existing text (no select-all, so typing appends)."""

    def createEditor(self, parent, option, index):
        editor = super().createEditor(parent, option, index)
        if isinstance(editor, QLineEdit):
            # opaque background, otherwise the cell's own text shows through underneath (ghosting)
            editor.setAutoFillBackground(True)
            editor.setStyleSheet("QLineEdit { background: palette(base); }")
        return editor

    def setEditorData(self, editor, index):
        super().setEditorData(editor, index)
        if isinstance(editor, QLineEdit):
            # The view selects all text right after opening the editor, so place the caret afterwards,
            # at the character under the mouse (end of text when not opened by a click).
            QTimer.singleShot(0, lambda: self._place_caret(editor))

    @staticmethod
    def _place_caret(editor: QLineEdit) -> None:
        try:
            pos = editor.mapFromGlobal(QCursor.pos())
            if editor.rect().contains(pos):
                editor.setCursorPosition(editor.cursorPositionAt(pos))
            else:
                editor.setCursorPosition(len(editor.text()))
            editor.deselect()
        except RuntimeError:  # editor already closed
            pass


def _edit_in_place(table: QTableWidget) -> None:
    table.setItemDelegate(KeepTextDelegate(table))
    # a single click opens the editor; plain key presses on a non-editing cell do not replace the content
    table.setEditTriggers(QTableWidget.CurrentChanged | QTableWidget.SelectedClicked
                          | QTableWidget.DoubleClicked | QTableWidget.EditKeyPressed)


class Worker(QThread):
    done = Signal(object)
    failed = Signal(str)
    status = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn(self.status.emit))
        except Exception as e:  # surfaced in the UI
            log.get("worker").exception("后台任务失败")
            self.failed.emit(f"{type(e).__name__}: {e}")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("视频字幕生成与翻译")
        self.resize(1200, 800)
        self.st = Settings.load()
        self.video: Path | None = None
        self.words: list[Word] = []
        self.breaks: list[int] = [0]
        self.translations: list[str] = []
        self._worker: Worker | None = None
        self.project_path: Path | None = None
        # layers ("words"/"breaks"/"tr") the user touched since the program last generated them; a false
        # positive (edited, then reverted) only costs one extra confirmation, so no diffing is done
        self._dirty: set[str] = set()
        self._tr_stale = False
        self._autosave_timer = QTimer(self, singleShot=True, interval=800)  # debounce: project file is ~2MB
        self._autosave_timer.timeout.connect(self._autosave_now)
        self._build_menu()

        root = QWidget()
        self.setCentralWidget(root)
        v = QVBoxLayout(root)

        bar = QHBoxLayout()
        self.btns: dict[str, QPushButton] = {}
        for key, text, fn in [
            ("video", "选择视频…", self.pick_video),
            ("asr", "1 提取音频并转写", self.run_asr),
            ("terms", "2 提取术语", self.run_terms),
            ("split", "3 LLM 断句", self.run_split),
            ("trans", "4 翻译", self.run_translate),
            ("export", "5 导出", self.run_export),
            ("settings", "设置", self.open_settings),
        ]:
            b = QPushButton(text)
            b.clicked.connect(fn)
            bar.addWidget(b)
            self.btns[key] = b
        bar.addStretch()
        v.addLayout(bar)
        self.info = QLabel("请先在“设置”中填写 ffmpeg 目录和 LLM 参数,密钥写入 apikey.json。然后选择视频。")
        v.addWidget(self.info)

        tabs = self.tabs = QTabWidget()
        tabs.currentChanged.connect(lambda _: self._flush_translations())
        v.addWidget(tabs, 1)

        # glossary tab
        gw = QWidget()
        gv = QVBoxLayout(gw)
        gb = QHBoxLayout()
        for text, fn in [("添加行", self.gl_add), ("删除选中行", self.gl_del),
                         ("加载术语表…", self.gl_load), ("保存术语表…", self.gl_save)]:
            b = QPushButton(text)
            b.clicked.connect(fn)
            gb.addWidget(b)
        gb.addStretch()
        gv.addLayout(gb)
        self.gl_table = QTableWidget(0, 3)
        self.gl_table.setHorizontalHeaderLabels(["原文", "译文", "备注"])
        self.gl_table.horizontalHeader().setStretchLastSection(True)
        self.gl_table.setColumnWidth(0, 300)
        self.gl_table.setColumnWidth(1, 300)
        _edit_in_place(self.gl_table)
        gv.addWidget(self.gl_table)
        gv.addWidget(QLabel("非空的“原文”列会作为 keyword biasing 提交给 ASR。编辑术语后再次点击“1”会用新术语重新转写"
                            "(新参数 = 新缓存,旧结果不丢);重新转写会重置断句和译文。"))
        tabs.addTab(gw, "术语表")

        # sentence tab
        sw = QWidget()
        sv = QVBoxLayout(sw)
        sv.addWidget(QLabel("拖拽分割线调整断句(以 word 为单位);双击单词 = 在此处新增分割线;双击分割线 = 删除。\n"
                            "单击单词选中(←/→ 移动选择),Delete/Backspace 删除该词,回车编辑、再按回车确认(Esc 取消)。"))
        self.view = SentenceView()
        self.view.breaksChanged.connect(self.on_breaks_changed)
        self.view.wordsChanged.connect(self.on_words_changed)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.view)
        sv.addWidget(scroll)
        tabs.addTab(sw, "断句")

        # translation tab
        self.tr_table = QTableWidget(0, 4)
        self.tr_table.setHorizontalHeaderLabels(["#", "时间", "原文", "译文(可编辑)"])
        self.tr_table.horizontalHeader().setStretchLastSection(True)
        self.tr_table.setColumnWidth(1, 150)
        self.tr_table.setColumnWidth(2, 420)
        _edit_in_place(self.tr_table)
        self.tr_table.itemChanged.connect(self.on_tr_edited)
        tabs.addTab(self.tr_table, "译文")

        self.statusBar().showMessage("就绪")

    # ---------- infra ----------
    def _llm(self) -> LLM:
        return LLM(self.st, load_keys()["llm_api_key"])

    def _run(self, fn, on_done):
        if self._worker and self._worker.isRunning():
            return
        for b in self.btns.values():
            b.setEnabled(False)
        w = Worker(fn)
        w.status.connect(self.statusBar().showMessage)
        w.done.connect(lambda r: (self._idle(), on_done(r)))
        w.failed.connect(lambda m: (self._idle(), self.statusBar().showMessage("失败"),
                                    QMessageBox.critical(self, "出错", m)))
        self._worker = w
        w.start()

    def _idle(self):
        for b in self.btns.values():
            b.setEnabled(True)

    def _edited(self, *layers: str) -> list[str]:
        has = {"words": bool(self.words), "breaks": self.breaks != [0], "tr": bool(self.translations)}
        names = {"words": "原文字词", "breaks": "断句", "tr": "译文"}
        return [names[k] for k in layers if k in self._dirty and has[k]]

    def _confirm_overwrite(self, *layers: str) -> bool:
        edited = self._edited(*layers)
        if not edited:
            return True
        r = QMessageBox.question(self, "确认覆盖", f"此操作会覆盖你已编辑的内容:{'、'.join(edited)}。\n\n是否继续?",
                                 QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return r == QMessageBox.Yes

    def _need_words(self) -> bool:
        if not self.words:
            QMessageBox.information(self, "提示", "请先完成转写。")
        return bool(self.words)

    # ---------- project state (manual edits survive restarts) ----------
    def _fingerprint(self) -> str:
        return cache.key_of([(w.text, w.start) for w in self.words])

    def _save_state(self):
        if self.words:
            cache.store("project", self._fingerprint(), {"breaks": self.breaks, "translations": self.translations})
            if self.project_path and self.st.autosave:
                self._autosave_timer.start()

    def _autosave_now(self):
        if self.project_path and self.words and self.st.autosave:
            self._write_project(self.project_path)

    # ---------- project file ----------
    def _build_menu(self):
        m = self.menuBar().addMenu("工程")
        for text, key, fn in [("打开工程…", "Ctrl+O", self.open_project), ("保存工程", "Ctrl+S", self.save_project),
                              ("另存为…", "Ctrl+Shift+S", self.save_project_as)]:
            a = m.addAction(text)
            a.setShortcut(key)
            a.triggered.connect(fn)

    def _snapshot(self) -> Project:
        return Project(str(self.video or ""), self.st.source_lang, self.st.target_lang, self.words, self.breaks,
                       self.translations, self._read_glossary())

    def _write_project(self, path: Path):
        try:
            self._snapshot().save(path)
        except OSError as e:
            self.statusBar().showMessage(f"工程保存失败:{e}")

    def save_project(self):
        if not self.project_path:
            return self.save_project_as()
        self._write_project(self.project_path)
        self.statusBar().showMessage(f"已保存工程:{self.project_path}")

    def save_project_as(self):
        if not self.words:
            return QMessageBox.information(self, "提示", "还没有可保存的转写结果。")
        stem = self.video.stem if self.video else "project"
        start = str((self.video.parent if self.video else Path()) / (stem + ".project" + SUFFIX))
        f, _ = QFileDialog.getSaveFileName(self, "保存工程", start, f"工程 (*{SUFFIX})")
        if f:
            self.project_path = Path(f)
            self.save_project()

    def open_project(self):
        f, _ = QFileDialog.getOpenFileName(self, "打开工程", "", f"工程 (*{SUFFIX});;所有文件 (*)")
        if not f:
            return
        try:
            p = Project.load(Path(f))
        except (OSError, ValueError, KeyError, TypeError) as e:
            return QMessageBox.critical(self, "打开工程失败", f"{type(e).__name__}: {e}")
        self.project_path = Path(f)
        self.words, self.breaks, self.translations = p.words, p.breaks, p.translations
        self._dirty = {"words", "breaks", "tr"}  # unknown provenance: assume edited
        self.video = Path(p.video) if p.video else None
        self.st.source_lang, self.st.target_lang = p.source_lang, p.target_lang
        self._set_glossary(p.glossary)
        self.refresh_all()
        missing = self.video and not self.video.exists()
        self.info.setText(f"视频:{p.video}" + ("(文件不存在,请重新选择)" if missing else ""))
        self.statusBar().showMessage(f"已打开工程:{f}({len(p.words)} 个词)")

    def closeEvent(self, e):
        self._autosave_timer.stop()
        if self.project_path and self.words and self.st.autosave:
            self._write_project(self.project_path)
        super().closeEvent(e)

    def _load_state(self):
        s = cache.load("project", self._fingerprint())
        self.breaks = s["breaks"] if s else [0]
        self.translations = s["translations"] if s else []

    # ---------- steps ----------
    def open_settings(self):
        SettingsDialog(self.st, self).exec()

    def pick_video(self):
        f, _ = QFileDialog.getOpenFileName(self, "选择视频", "", "视频 (*.mp4 *.mkv *.mov *.avi *.webm *.flv *.ts *.m4v);;所有文件 (*)")
        if f:
            self.video = Path(f)
            self.info.setText(f"视频:{f}")

    def run_asr(self):
        if not self.video:
            return QMessageBox.information(self, "提示", "请先选择视频。")
        if not self._confirm_overwrite("words", "breaks", "tr"):
            return
        terms = glossary.keyterms(self._read_glossary())

        def job(say):
            say("ffmpeg 提取音频…")
            media = audio.extract_audio(self.video, self.st.ffmpeg_dir)
            say("ASR 转写中(命中缓存则立即返回)…")
            words, _ = asr.transcribe(media, self.st, load_keys()["asr_api_key"], terms, say)
            return words

        def done(words):
            self.words = words
            self._load_state()
            # state restored from the project cache may carry earlier manual edits: treat it as edited
            self._dirty = {"breaks", "tr"}
            self.refresh_all()
            self.statusBar().showMessage(f"转写完成:{len(words)} 个词" + (f",使用 {len(terms)} 条术语 biasing" if terms else ""))

        self._run(job, done)

    def run_terms(self):
        if not self._need_words():
            return
        existing = self._read_glossary()

        def job(say):
            say("LLM 提取术语…")
            return glossary.extract(self._llm(), self.words, self.st.target_lang, existing)

        def done(new):
            have = {t.src.lower() for t in existing}
            self._set_glossary(existing + [t for t in new if t.src.lower() not in have])
            self.statusBar().showMessage(f"新增 {len(new)} 条术语候选,请审阅编辑")

        self._run(job, done)

    def run_split(self):
        if not self._need_words() or not self._confirm_overwrite("breaks", "tr"):
            return

        def job(say):
            return segment.split(self._llm(), self.words, lambda d, t: say(f"LLM 断句 {d}/{t}"))

        def done(breaks):
            self.breaks = breaks
            self.translations = []
            self._dirty -= {"breaks", "tr"}
            self._save_state()
            self.refresh_all()
            self.statusBar().showMessage(f"断句完成:{len(breaks)} 句")

        self._run(job, done)

    def run_translate(self):
        if not self._need_words() or not self._confirm_overwrite("tr"):
            return
        terms = self._read_glossary()

        def job(say):
            return translate.translate(self._llm(), self.words, self.breaks, terms, self.st.target_lang,
                                       lambda d, t: say(f"翻译 {d}/{t}"))

        def done(res):
            self.translations = res
            self._dirty.discard("tr")
            self._save_state()
            self.refresh_translations()
            self.statusBar().showMessage("翻译完成")

        self._run(job, done)

    def run_export(self):
        if not self._need_words():
            return
        n = len(sentences_from_breaks(self.words, self.breaks))
        if len(self.translations) != n or not all(self.translations):
            return QMessageBox.information(self, "提示", "译文与当前断句不一致,请先重新翻译。")
        d = QFileDialog.getExistingDirectory(self, "选择输出目录", str(self.video.parent if self.video else ""))
        if not d:
            return
        paths = export.write_all(Path(d), self.video.stem if self.video else "output", self.words, self.breaks,
                                 self.translations, self.st.gap_threshold if self.st.close_gaps else 0.0)
        QMessageBox.information(self, "导出完成", "\n".join(str(p) for p in paths))

    # ---------- views ----------
    def refresh_all(self):
        self.view.set_data(self.words, self.breaks)
        self.refresh_translations()

    def on_breaks_changed(self, breaks):
        self.breaks = breaks
        self._dirty.add("breaks")
        self.translations = []  # sentences changed: translation is stale
        self._save_state()
        self.refresh_translations()

    def on_words_changed(self, words, breaks):
        n_old = len(sentences_from_breaks(self.words, self.breaks))
        self.words, self.breaks = words, breaks
        self._dirty.add("words")
        if len(sentences_from_breaks(words, breaks)) != n_old:
            self.translations = []  # a sentence vanished: translations no longer line up
        self._save_state()
        self.refresh_all()

    def _flush_translations(self):
        if self._tr_stale and self.tabs.currentWidget() is self.tr_table:
            self.refresh_translations()

    def refresh_translations(self):
        if self.tabs.currentWidget() is not self.tr_table:
            self._tr_stale = True  # rebuilding ~1000+ rows on every drag is wasteful; do it when the tab is shown
            return
        self._tr_stale = False
        sents = sentences_from_breaks(self.words, self.breaks)
        self.tr_table.blockSignals(True)
        self.tr_table.setRowCount(len(sents))
        for i, s in enumerate(sents):
            cells = [str(i + 1), f"{s[0].start:.2f} → {s[-1].end:.2f}", speaker_text(s),
                     self.translations[i] if i < len(self.translations) else ""]
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                if c != 3:
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                self.tr_table.setItem(i, c, it)
        self.tr_table.blockSignals(False)
        self.tr_table.resizeRowsToContents()

    def on_tr_edited(self, item):
        if item.column() != 3:
            return
        n = self.tr_table.rowCount()
        if len(self.translations) != n:
            self.translations = [self.tr_table.item(i, 3).text() for i in range(n)]
        self.translations[item.row()] = item.text()
        self._dirty.add("tr")
        self._save_state()

    # ---------- glossary ----------
    def _read_glossary(self) -> list[glossary.Term]:
        out = []
        for r in range(self.gl_table.rowCount()):
            cell = lambda c: (self.gl_table.item(r, c).text().strip() if self.gl_table.item(r, c) else "")  # noqa: E731
            if cell(0):
                out.append(glossary.Term(cell(0), cell(1), cell(2)))
        return out

    def _set_glossary(self, terms):
        self.gl_table.setRowCount(len(terms))
        for r, t in enumerate(terms):
            for c, text in enumerate((t.src, t.tgt, t.note)):
                self.gl_table.setItem(r, c, QTableWidgetItem(text))

    def gl_add(self):
        self.gl_table.insertRow(self.gl_table.rowCount())

    def gl_del(self):
        for r in sorted({i.row() for i in self.gl_table.selectedIndexes()}, reverse=True):
            self.gl_table.removeRow(r)

    def gl_load(self):
        f, _ = QFileDialog.getOpenFileName(self, "加载术语表", "", "JSON (*.json)")
        if f:
            self._set_glossary(glossary.load(Path(f)))

    def gl_save(self):
        f, _ = QFileDialog.getSaveFileName(self, "保存术语表", "glossary.json", "JSON (*.json)")
        if f:
            glossary.save(self._read_glossary(), Path(f))
