from __future__ import annotations

import json

from PySide6.QtWidgets import (QCheckBox, QDialog, QDoubleSpinBox, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QWidget)

from ..config import APIKEY_PATH, Settings, load_keys


class SettingsDialog(QDialog):
    def __init__(self, st: Settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.resize(640, 520)
        self.st = st
        form = QFormLayout(self)

        self.ffmpeg = QLineEdit(st.ffmpeg_dir)
        browse = QPushButton("浏览…")
        browse.clicked.connect(self._browse)
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.ffmpeg)
        h.addWidget(browse)
        form.addRow("ffmpeg 安装目录", row)

        self.asr_url = QLineEdit(st.asr_url)
        self.asr_model = QLineEdit(st.asr_model)
        self.diarize = QCheckBox("启用说话人分离 (diarize)")
        self.diarize.setChecked(st.diarize)
        self.asr_extra = QPlainTextEdit(json.dumps(st.asr_extra, ensure_ascii=False, indent=2))
        form.addRow("ASR URL", self.asr_url)
        form.addRow("ASR 模型", self.asr_model)
        form.addRow("", self.diarize)
        form.addRow("ASR 额外请求参数\n(JSON,合并进请求体)", self.asr_extra)

        self.llm_url = QLineEdit(st.llm_base_url)
        self.llm_model = QLineEdit(st.llm_model)
        form.addRow("LLM API URL (OpenAI 格式)", self.llm_url)
        form.addRow("LLM 模型 ID", self.llm_model)

        self.src = QLineEdit(st.source_lang)
        self.src.setPlaceholderText("留空 = 自动检测;如 en / ja / zh")
        self.tgt = QLineEdit(st.target_lang)
        self.tgt.setPlaceholderText("如 zh / 简体中文 / English")
        form.addRow("源语言", self.src)
        form.addRow("目标语言", self.tgt)

        self.close_gaps = QCheckBox("导出时闭合小间隙(延长前一个字幕块至下一块开头)")
        self.close_gaps.setChecked(st.close_gaps)
        self.gap = QDoubleSpinBox()
        self.gap.setRange(0.0, 10.0)
        self.gap.setSingleStep(0.05)
        self.gap.setDecimals(2)
        self.gap.setSuffix(" 秒")
        self.gap.setValue(st.gap_threshold)
        self.gap.setEnabled(st.close_gaps)
        self.close_gaps.toggled.connect(self.gap.setEnabled)
        form.addRow("", self.close_gaps)
        form.addRow("闭合阈值(间隙 ≤ 此值才闭合)", self.gap)

        self.autosave = QCheckBox("自动保存工程文件(断句、翻译、编辑后及关闭时)")
        self.autosave.setChecked(st.autosave)
        form.addRow("", self.autosave)

        keys = load_keys()
        ok = lambda v: "已配置" if v else "未配置"  # noqa: E731
        form.addRow(QLabel(f"密钥存放于 {APIKEY_PATH.name}(不在此编辑)。ASR key: {ok(keys['asr_api_key'])};"
                           f"LLM key: {ok(keys['llm_api_key'])}"))

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "选择 ffmpeg 安装目录", self.ffmpeg.text())
        if d:
            self.ffmpeg.setText(d)

    def _accept(self):
        try:
            extra = json.loads(self.asr_extra.toPlainText() or "{}")
        except json.JSONDecodeError as e:
            QMessageBox.warning(self, "JSON 错误", f"ASR 额外参数不是合法 JSON:{e}")
            return
        st = self.st
        st.ffmpeg_dir = self.ffmpeg.text().strip()
        st.asr_url = self.asr_url.text().strip()
        st.asr_model = self.asr_model.text().strip()
        st.diarize = self.diarize.isChecked()
        st.asr_extra = extra
        st.llm_base_url = self.llm_url.text().strip()
        st.llm_model = self.llm_model.text().strip()
        st.source_lang = self.src.text().strip()
        st.target_lang = self.tgt.text().strip() or "zh"
        st.close_gaps = self.close_gaps.isChecked()
        st.gap_threshold = self.gap.value()
        st.autosave = self.autosave.isChecked()
        st.save()
        self.accept()
