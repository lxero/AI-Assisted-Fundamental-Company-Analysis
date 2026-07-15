from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QProgressBar,
    QSpinBox,
    QSplitter,
    QHeaderView,
    QTextEdit,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.llm.client import PROVIDERS
from src.orchestrator.workflow import OUTPUTS

from .backend import AnalysisRequest, AnalysisResult
from .worker import AnalysisThread


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("AI 基本面分析桌面版 - 单只分析原型")
        self.resize(1420, 920)

        self._thread: AnalysisThread | None = None
        self._paused_result: AnalysisResult | None = None
        self._latest_result: AnalysisResult | None = None
        self._last_request: AnalysisRequest | None = None
        self._discard_paused_result = False
        self._wave_items: dict[int, QTreeWidgetItem] = {}
        self._skill_items: dict[str, QTreeWidgetItem] = {}
        self._skill_wave_index: dict[str, int] = {}

        self._build_ui()
        self._bind_state()

    def _build_ui(self) -> None:
        root = QWidget(self)
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(10)

        top_splitter = QSplitter(Qt.Orientation.Horizontal, self)
        outer.addWidget(top_splitter, 1)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setSpacing(10)

        input_box = QGroupBox("分析输入")
        form = QFormLayout(input_box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self.target_edit = QLineEdit()
        self.target_edit.setPlaceholderText("例如：贵州茅台")
        form.addRow("公司名称", self.target_edit)

        self.code_edit = QLineEdit()
        self.code_edit.setPlaceholderText("例如：600519，可留空")
        form.addRow("股票代码", self.code_edit)

        self.provider_combo = QComboBox()
        self.provider_combo.addItem("默认（读取 .env）", "")
        for name in PROVIDERS:
            self.provider_combo.addItem(name, name)
        form.addRow("供应商", self.provider_combo)

        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.model_combo.setPlaceholderText("选择供应商后自动填充默认模型，也可手动改写")
        form.addRow("模型", self.model_combo)

        self.workers_spin = QSpinBox()
        self.workers_spin.setRange(1, 16)
        self.workers_spin.setValue(4)
        form.addRow("并发数", self.workers_spin)

        self.context_file_edit = QLineEdit()
        self.context_file_edit.setPlaceholderText("额外背景文件路径（可选）")
        browse_btn = QPushButton("浏览")
        browse_btn.clicked.connect(self._browse_context_file)
        file_row = QHBoxLayout()
        file_row.addWidget(self.context_file_edit, 1)
        file_row.addWidget(browse_btn)
        form.addRow("背景文件", self._wrap(file_row))

        self.context_edit = QTextEdit()
        self.context_edit.setPlaceholderText("可直接贴背景信息，也可留空")
        self.context_edit.setFixedHeight(140)
        form.addRow("背景文本", self.context_edit)

        left_layout.addWidget(input_box)

        button_box = QGroupBox("控制")
        buttons = QGridLayout(button_box)
        self.start_btn = QPushButton("开始分析")
        self.pause_btn = QPushButton("暂停分析")
        self.resume_btn = QPushButton("继续分析")
        self.stop_btn = QPushButton("终止")
        self.open_output_btn = QPushButton("打开输出目录")
        self.clear_log_btn = QPushButton("清空日志")

        self.start_btn.clicked.connect(self.start_analysis)
        self.pause_btn.clicked.connect(self.pause_analysis)
        self.resume_btn.clicked.connect(self.resume_analysis)
        self.stop_btn.clicked.connect(self.stop_analysis)
        self.open_output_btn.clicked.connect(self.open_output_dir)
        self.clear_log_btn.clicked.connect(self.clear_log)
        self.provider_combo.currentIndexChanged.connect(self._sync_model_options)

        buttons.addWidget(self.start_btn, 0, 0)
        buttons.addWidget(self.pause_btn, 0, 1)
        buttons.addWidget(self.resume_btn, 1, 0)
        buttons.addWidget(self.stop_btn, 1, 1)
        buttons.addWidget(self.open_output_btn, 2, 0)
        buttons.addWidget(self.clear_log_btn, 2, 1)
        left_layout.addWidget(button_box)

        state_box = QGroupBox("运行状态")
        state_layout = QVBoxLayout(state_box)
        self.status_label = QLabel("空闲")
        self.wave_label = QLabel("Wave: -")
        self.skill_label = QLabel("Skill: -")
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("%v / %m")
        state_layout.addWidget(self.status_label)
        state_layout.addWidget(self.wave_label)
        state_layout.addWidget(self.skill_label)
        state_layout.addWidget(self.progress_bar)
        left_layout.addWidget(state_box)
        left_layout.addStretch(1)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setSpacing(10)

        tabs = QTabWidget()
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.log_view.setFont(QFont("Consolas", 10))
        tabs.addTab(self.log_view, "日志")

        self.result_view = QPlainTextEdit()
        self.result_view.setReadOnly(True)
        self.result_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.result_view.setFont(QFont("Consolas", 10))
        tabs.addTab(self.result_view, "结果预览")

        self.wave_tree = QTreeWidget()
        self.wave_tree.setColumnCount(3)
        self.wave_tree.setHeaderLabels(["Wave / Skill", "状态", "耗时"])
        self.wave_tree.header().setStretchLastSection(False)
        self.wave_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.wave_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.wave_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        tabs.addTab(self.wave_tree, "Wave状态")
        right_layout.addWidget(tabs, 1)

        self.output_label = QLabel("输出: -")
        right_layout.addWidget(self.output_label)

        top_splitter.addWidget(left)
        top_splitter.addWidget(right)
        top_splitter.setStretchFactor(0, 0)
        top_splitter.setStretchFactor(1, 1)
        top_splitter.setSizes([520, 900])

        self._set_idle_state()
        self._sync_model_options()

    def _wrap(self, layout: QHBoxLayout) -> QWidget:
        widget = QWidget()
        widget.setLayout(layout)
        return widget

    def _bind_state(self) -> None:
        self._refresh_buttons()

    def _browse_context_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择背景信息文件",
            str(Path.cwd()),
            "Text Files (*.txt *.md);;All Files (*.*)",
        )
        if path:
            self.context_file_edit.setText(path)

    def _build_request(self) -> AnalysisRequest:
        extra_context = self.context_edit.toPlainText().strip()
        file_path = self.context_file_edit.text().strip()
        if file_path:
            extra_context = file_path
        model = self.model_combo.currentText().strip()
        return AnalysisRequest(
            target=self.target_edit.text().strip(),
            code=self.code_edit.text().strip(),
            extra_context=extra_context,
            provider=self.provider_combo.currentData() or None,
            model=model or None,
            workers=int(self.workers_spin.value()),
            output_dir=OUTPUTS,
        )

    def _sync_model_options(self, *_args) -> None:
        provider = self.provider_combo.currentData() or ""
        previous_model = self.model_combo.currentText().strip()
        self.model_combo.blockSignals(True)
        try:
            self.model_combo.clear()
            models: list[str] = []
            if provider and provider in PROVIDERS:
                default_model = PROVIDERS[provider]["default_model"]
                models = [default_model]
                if provider == "codex":
                    models.extend(["gpt-5.5", "gpt-5.5-mini", "gpt-5.1", "gpt-5.1-mini"])
                elif provider == "deepseek":
                    models.extend(["deepseek-v4-pro", "deepseek-v4-flash", "deepseek-chat", "deepseek-reasoner"])
                elif provider == "ark":
                    models.extend(["ark-code-latest", "glm-latest", "doubao-seed-2.0-pro", "minimax-m3"])
                elif provider == "xfyun":
                    models.extend(["xopkimik26", "xopglm51", "xopglmkimi", "xopglm33", "xopglm32"])
            else:
                default_provider = PROVIDERS.get("codex", {})
                models = [default_provider.get("default_model", "gpt-5.5")]

            for model in dict.fromkeys(models):
                self.model_combo.addItem(model)

            chosen = previous_model if previous_model in models else (models[0] if models else "")
            if chosen:
                idx = self.model_combo.findText(chosen)
                if idx >= 0:
                    self.model_combo.setCurrentIndex(idx)
                else:
                    self.model_combo.setEditText(chosen)
        finally:
            self.model_combo.blockSignals(False)

    def _reset_wave_tree(self) -> None:
        self.wave_tree.clear()
        self._wave_items.clear()
        self._skill_items.clear()
        self._skill_wave_index.clear()

    def _brush_for_state(self, state: str) -> QBrush:
        palette = {
            "waiting": QColor("#6b7280"),
            "running": QColor("#2563eb"),
            "done": QColor("#16a34a"),
            "failed": QColor("#dc2626"),
            "skipped": QColor("#a16207"),
            "current": QColor("#9333ea"),
        }
        return QBrush(palette.get(state, QColor("#374151")))

    def _apply_state(self, item: QTreeWidgetItem, state: str, elapsed: object = None) -> None:
        text_map = {
            "waiting": "等待",
            "running": "运行中",
            "done": "完成",
            "failed": "失败",
            "skipped": "已恢复前完成",
            "current": "当前 wave",
        }
        item.setText(1, text_map.get(state, state))
        item.setText(2, "" if elapsed is None else f"{float(elapsed):.1f}s")
        brush = self._brush_for_state(state)
        for col in range(3):
            item.setForeground(col, brush)
        font = item.font(0)
        font.setBold(state in {"running", "done", "failed", "current"})
        item.setFont(0, font)

    def _build_wave_tree(self, payload: object) -> None:
        data = payload if isinstance(payload, dict) else {}
        waves = data.get("waves") or []
        completed = set(data.get("completed_skills") or [])
        self._reset_wave_tree()
        for idx, wave in enumerate(waves, 1):
            wave_item = QTreeWidgetItem([f"Wave {idx}", "等待", ""])
            self.wave_tree.addTopLevelItem(wave_item)
            self._wave_items[idx] = wave_item
            self._apply_state(wave_item, "waiting")
            for name in wave:
                skill_item = QTreeWidgetItem([name, "等待", ""])
                wave_item.addChild(skill_item)
                self._skill_items[name] = skill_item
                self._skill_wave_index[name] = idx
                if name in completed:
                    self._apply_state(skill_item, "skipped")
                else:
                    self._apply_state(skill_item, "waiting")
            wave_item.setExpanded(True)
        self.wave_tree.expandAll()

    def _set_wave_row_state(self, wave_index: int, state: str) -> None:
        item = self._wave_items.get(int(wave_index))
        if not item:
            return
        self._apply_state(item, state)
        if state == "running":
            item.setExpanded(True)

    def _set_skill_row_state(self, name: str, state: str, elapsed: object = None) -> None:
        item = self._skill_items.get(name)
        if not item:
            return
        self._apply_state(item, state, elapsed)
        wave_index = self._skill_wave_index.get(name)
        if wave_index is not None and state == "running":
            parent = self._wave_items.get(int(wave_index))
            if parent:
                self._apply_state(parent, "current")

    def _ensure_valid(self) -> bool:
        if not self.target_edit.text().strip():
            QMessageBox.warning(self, "缺少输入", "请先填写公司名称。")
            return False
        return True

    def _start_thread(self, *, initial_results=None) -> None:
        request = self._build_request()
        self._last_request = request
        self._discard_paused_result = False
        self._thread = AnalysisThread(request, initial_results=initial_results, parent=self)
        self._thread.log.connect(self._append_log)
        self._thread.status.connect(self._set_status)
        self._thread.progress.connect(self._set_progress)
        self._thread.wave.connect(self._set_wave)
        self._thread.skill.connect(self._set_skill)
        self._thread.plan_ready.connect(self._build_wave_tree)
        self._thread.wave_state.connect(self._set_wave_row_state)
        self._thread.skill_state.connect(self._set_skill_row_state)
        self._thread.failed.connect(self._on_failed)
        self._thread.finished_ok.connect(self._on_finished)
        self._thread.finished_paused.connect(self._on_paused)
        self._thread.finished.connect(self._on_thread_finished)
        self._thread.start()
        self._set_running_state()
        self._reset_wave_tree()
        self._append_log(f"开始分析：{request.target or '-'}")

    def start_analysis(self) -> None:
        if not self._ensure_valid():
            return
        if self._thread and self._thread.isRunning():
            QMessageBox.information(self, "正在运行", "当前任务还在运行，请先暂停。")
            return
        self._paused_result = None
        self._start_thread()

    def pause_analysis(self) -> None:
        if self._thread and self._thread.isRunning():
            self._thread.request_pause()
        else:
            self._append_log("当前没有运行中的任务。")

    def resume_analysis(self) -> None:
        if not self._ensure_valid():
            return
        if not self._paused_result:
            QMessageBox.information(self, "无法继续", "没有可恢复的暂停结果。")
            return
        if self._thread and self._thread.isRunning():
            QMessageBox.information(self, "正在运行", "当前任务还在运行，请先暂停。")
            return
        self._start_thread(initial_results=self._paused_result.results)

    def stop_analysis(self) -> None:
        if self._thread and self._thread.isRunning():
            self._discard_paused_result = True
            self._thread.request_pause()
            self._append_log("已请求暂停；暂停完成后可选择放弃恢复。")
        else:
            self._paused_result = None
            self._discard_paused_result = False
            self._append_log("已清理暂停状态。")
            self._set_idle_state()

    def open_output_dir(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(OUTPUTS)))

    def clear_log(self) -> None:
        self.log_view.clear()
        self.result_view.clear()

    def _append_log(self, message: str) -> None:
        self.log_view.appendPlainText(message)

    def _set_status(self, message: str) -> None:
        self.status_label.setText(message)

    def _set_wave(self, message: str) -> None:
        self.wave_label.setText(f"Wave: {message}")

    def _set_skill(self, message: str) -> None:
        self.skill_label.setText(f"Skill: {message or '-'}")

    def _set_progress(self, value: int, maximum: int) -> None:
        self.progress_bar.setMaximum(maximum)
        self.progress_bar.setValue(value)
        self.progress_bar.setFormat(f"%v / %m")

    def _set_running_state(self) -> None:
        self.start_btn.setEnabled(False)
        self.pause_btn.setEnabled(True)
        self.resume_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)

    def _set_idle_state(self) -> None:
        running = self._thread is not None and self._thread.isRunning()
        self.start_btn.setEnabled(not running)
        self.pause_btn.setEnabled(running)
        self.resume_btn.setEnabled(self._paused_result is not None and not running)
        self.stop_btn.setEnabled(self._paused_result is not None or running)

    def _refresh_buttons(self) -> None:
        self._set_idle_state()

    def _format_result_preview(self, result: AnalysisResult, *, status: str) -> str:
        meta = result.results.get("_meta") if isinstance(result.results, dict) else {}
        meta = meta if isinstance(meta, dict) else {}
        provider = meta.get("provider") or result.request.provider or "-"
        model = meta.get("model") or result.request.model or "-"
        base_url = meta.get("base_url") or "-"
        elapsed = meta.get("elapsed_sec")
        generated_at = meta.get("generated_at") or "-"
        completed_skills = result.results.get("_completed_skills") if isinstance(result.results, dict) else []
        if not isinstance(completed_skills, list):
            completed_skills = []

        lines: list[str] = [
            "=== 结果摘要 ===",
            f"目标: {result.target_full}",
            f"状态: {status}",
            f"手动数据: {'是' if result.used_manual else '否'}",
            f"Markdown: {result.markdown_path or '-'}",
            f"供应商: {provider}",
            f"模型: {model}",
            f"接口地址: {base_url}",
            f"生成时间: {generated_at}",
        ]
        if elapsed is not None:
            try:
                lines.append(f"总耗时: {float(elapsed):.1f}s")
            except (TypeError, ValueError):
                lines.append(f"总耗时: {elapsed}")

        if completed_skills:
            lines.append(f"已完成 Skill: {', '.join(completed_skills)}")

        return "\n".join(lines) + "\n"

    def _on_finished(self, result: AnalysisResult) -> None:
        self._latest_result = result
        self._paused_result = None
        self._discard_paused_result = False
        self.result_view.setPlainText(self._format_result_preview(result, status="已完成"))
        self.output_label.setText(f"输出: {result.markdown_path or '-'}")
        self._append_log(f"完成，结果已保存: {result.markdown_path}")
        self._set_idle_state()

    def _on_paused(self, result: AnalysisResult) -> None:
        if self._discard_paused_result:
            self._paused_result = None
            self._discard_paused_result = False
            self.result_view.setPlainText(self._format_result_preview(result, status="已终止（暂停结果已丢弃）"))
            self.output_label.setText("输出: 已终止")
            self._append_log("任务已终止，暂停结果已丢弃。")
        else:
            self._paused_result = result
            self.result_view.setPlainText(self._format_result_preview(result, status="已暂停"))
            self.output_label.setText("输出: 暂停中，尚未保存最终 Markdown")
            self._append_log("任务已暂停，可以继续或终止。")
        self._set_idle_state()

    def _on_failed(self, trace: str) -> None:
        self.result_view.setPlainText(trace)
        self._append_log("运行失败，详情见结果预览。")
        self._set_idle_state()

    def _on_thread_finished(self) -> None:
        self._thread = None
        self._set_idle_state()
