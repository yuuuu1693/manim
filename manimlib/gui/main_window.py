from __future__ import annotations

import sys
import json
import os
import difflib
from pathlib import Path

from PySide6.QtCore import QProcess, QSettings, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QTextCursor
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from manimlib.ai import (
    DEFAULT_PROVIDER_BASE_URL,
    DEFAULT_PROVIDER_MODEL,
    DEFAULT_PROVIDER_TIMEOUT,
    generate_code,
    parse_image,
)
from manimlib.code_checker import apply_safe_fixes, check_code, detect_scene_names
from manimlib.gui.generation_worker import GenerationWorker
from manimlib.gui.ai_repair_worker import AIRepairWorker
from manimlib.gui.ai_settings_dialog import AISettingsDialog
from manimlib.gui.log_panel import LogPanel
from manimlib.gui.preview_widget import PreviewWidget
from manimlib.gui.render_controller import (
    build_render_args,
    check_render_environment,
    classify_render_failure,
    get_preview_output_path,
    parse_render_progress,
)
from manimlib.gui.syntax_highlighter import PythonHighlighter


class MainWindow(QMainWindow):
    def __init__(self, settings: QSettings | None = None):
        super().__init__()
        self.setWindowTitle("ManimGL 动画助手")
        self.resize(1100, 760)
        self.project_root = Path(__file__).resolve().parents[2]
        self.generated_file = self.project_root / "generated" / "gui_generated_scene.py"
        self.render_process = QProcess(self)
        self.render_process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.render_process.readyReadStandardOutput.connect(self._read_render_output)
        self.render_process.started.connect(self._render_started)
        self.render_process.finished.connect(self._render_finished)
        self.render_process.errorOccurred.connect(self._render_error)
        self.settings = settings or QSettings("ManimGLAssistant", "DesktopGUI")
        self.history: list[str] = []
        self.ai_environ: dict[str, str] = {}
        self.generation_worker: GenerationWorker | None = None
        self.ai_repair_worker: AIRepairWorker | None = None
        self.ai_repair_original = ""
        self.pending_preview_path: Path | None = None
        self.render_output_buffer = ""
        self.render_timed_out = False
        self.render_timeout_timer = QTimer(self)
        self.render_timeout_timer.setSingleShot(True)
        self.render_timeout_timer.timeout.connect(self._render_timeout)
        self._build_ui()
        self._restore_settings()

    def _build_ui(self) -> None:
        root = QWidget()
        layout = QVBoxLayout(root)

        layout.addWidget(QLabel("动画需求"))
        self.prompt_edit = QPlainTextEdit()
        self.prompt_edit.setPlaceholderText(
            "例如：在左侧画一个红色圆形，让圆形向右移动持续2秒"
        )
        self.prompt_edit.setMaximumHeight(100)
        layout.addWidget(self.prompt_edit)

        buttons = QHBoxLayout()
        self.history_combo = QComboBox()
        self.history_combo.setMinimumWidth(220)
        self.history_combo.setPlaceholderText("最近生成记录")
        self.history_combo.textActivated.connect(self.prompt_edit.setPlainText)
        buttons.addWidget(self.history_combo)
        self.generation_mode_combo = QComboBox()
        self.generation_mode_combo.addItems(["自动生成", "本地规则", "大模型"])
        self.generation_mode_combo.setToolTip(
            "自动生成会优先使用已配置的大模型，失败时回退到本地规则"
        )
        buttons.addWidget(self.generation_mode_combo)
        ai_settings_button = QPushButton("AI 配置")
        ai_settings_button.clicked.connect(self.configure_ai)
        buttons.addWidget(ai_settings_button)
        self.generate_button = QPushButton("生成代码")
        self.generate_button.clicked.connect(self.generate_source)
        image_button = QPushButton("识别图片")
        image_button.clicked.connect(self.generate_from_image)
        check_button = QPushButton("检查代码")
        check_button.clicked.connect(self.check_source)
        fix_button = QPushButton("安全修复")
        fix_button.clicked.connect(self.repair_source)
        self.ai_repair_button = QPushButton("AI 修复")
        self.ai_repair_button.setToolTip("让大模型结合检查结果和渲染错误修复当前代码")
        self.ai_repair_button.clicked.connect(self.repair_source_with_ai)
        open_button = QPushButton("打开代码")
        open_button.clicked.connect(self.open_source)
        export_button = QPushButton("导出源码")
        export_button.clicked.connect(self.export_source)
        self.render_button = QPushButton("运行预览")
        self.render_button.clicked.connect(self.render_scene)
        self.stop_button = QPushButton("停止")
        self.stop_button.clicked.connect(self.stop_render)
        self.stop_button.setEnabled(False)
        buttons.addWidget(self.generate_button)
        buttons.addWidget(image_button)
        buttons.addWidget(check_button)
        buttons.addWidget(fix_button)
        buttons.addWidget(self.ai_repair_button)
        buttons.addWidget(open_button)
        buttons.addWidget(export_button)
        buttons.addWidget(self.render_button)
        buttons.addWidget(self.stop_button)
        buttons.addStretch()
        layout.addLayout(buttons)

        render_options = QHBoxLayout()
        render_options.addWidget(QLabel("场景"))
        self.scene_combo = QComboBox()
        self.scene_combo.setMinimumWidth(150)
        render_options.addWidget(self.scene_combo)
        render_options.addWidget(QLabel("模式"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["实时预览", "保存最终帧", "导出视频"])
        render_options.addWidget(self.mode_combo)
        render_options.addWidget(QLabel("质量"))
        self.quality_combo = QComboBox()
        self.quality_combo.addItems(["低清 480p", "中清 720p", "高清 1080p"])
        render_options.addWidget(self.quality_combo)
        render_options.addWidget(QLabel("Python"))
        self.python_edit = QLineEdit(sys.executable)
        self.python_edit.setMinimumWidth(220)
        render_options.addWidget(self.python_edit)
        python_button = QPushButton("选择解释器")
        python_button.clicked.connect(self.select_python_interpreter)
        render_options.addWidget(python_button)
        render_options.addWidget(QLabel("超时"))
        self.render_timeout_spin = QSpinBox()
        self.render_timeout_spin.setRange(10, 3600)
        self.render_timeout_spin.setValue(300)
        self.render_timeout_spin.setSuffix(" 秒")
        render_options.addWidget(self.render_timeout_spin)
        output_button = QPushButton("打开输出目录")
        output_button.clicked.connect(self.open_output_directory)
        render_options.addWidget(output_button)
        render_options.addStretch()
        layout.addLayout(render_options)

        self.render_progress = QProgressBar()
        self.render_progress.setRange(0, 100)
        self.render_progress.setValue(0)
        self.render_progress.setFormat("等待渲染")
        layout.addWidget(self.render_progress)

        splitter = QSplitter()
        self.source_edit = QPlainTextEdit()
        self.source_edit.setPlaceholderText("生成的 ManimGL 场景代码")
        self.highlighter = PythonHighlighter(self.source_edit.document())
        self.source_edit.document().modificationChanged.connect(self._update_title)
        splitter.addWidget(self.source_edit)
        self.preview_widget = PreviewWidget()
        splitter.addWidget(self.preview_widget)
        splitter.setSizes([700, 400])
        layout.addWidget(splitter, 1)

        self.log_panel = LogPanel()
        self.log_panel.setMaximumHeight(150)
        layout.addWidget(self.log_panel)
        self.setCentralWidget(root)

    def generate_source(self) -> None:
        if self.generation_worker is not None and self.generation_worker.isRunning():
            self.log_panel.write("代码生成任务正在运行")
            return
        modes = {"自动生成": "auto", "本地规则": "local", "大模型": "provider"}
        prompt = self.prompt_edit.toPlainText()
        self.generation_worker = GenerationWorker(
            prompt,
            modes[self.generation_mode_combo.currentText()],
            environ=self._provider_environ(),
            parent=self,
        )
        self.generation_worker.succeeded.connect(
            lambda result: self._generation_succeeded(result, prompt)
        )
        self.generation_worker.failed.connect(self._generation_failed)
        self.generation_worker.finished.connect(self._generation_finished)
        self.generate_button.setEnabled(False)
        self.log_panel.write("正在生成代码…")
        self.generation_worker.start()

    def configure_ai(self) -> None:
        dialog = AISettingsDialog(self._provider_environ(), self)
        if dialog.exec() != AISettingsDialog.DialogCode.Accepted:
            return
        self.ai_environ = dialog.provider_environ()
        self._save_provider_settings()
        self.log_panel.write(
            f"大模型配置已更新：{self.ai_environ['MANIM_AI_MODEL']}"
        )

    def _provider_environ(self) -> dict[str, str]:
        values = {
            "MANIM_AI_BASE_URL": os.environ.get(
                "MANIM_AI_BASE_URL", DEFAULT_PROVIDER_BASE_URL
            ),
            "MANIM_AI_MODEL": os.environ.get("MANIM_AI_MODEL", DEFAULT_PROVIDER_MODEL),
            "MANIM_AI_API_KEY": os.environ.get("MANIM_AI_API_KEY", ""),
            "MANIM_AI_TIMEOUT": os.environ.get("MANIM_AI_TIMEOUT", DEFAULT_PROVIDER_TIMEOUT),
        }
        values.update(self.ai_environ)
        return values

    def _save_provider_settings(self) -> None:
        self.settings.setValue(
            "ai/base_url", self.ai_environ.get("MANIM_AI_BASE_URL", "")
        )
        self.settings.setValue("ai/model", self.ai_environ.get("MANIM_AI_MODEL", ""))
        self.settings.setValue(
            "ai/timeout", self.ai_environ.get("MANIM_AI_TIMEOUT", DEFAULT_PROVIDER_TIMEOUT)
        )
        self.settings.sync()

    def _generation_succeeded(self, result, prompt: str) -> None:
        self.source_edit.setPlainText(result.source)
        self.source_edit.document().setModified(True)
        self._record_prompt(prompt)
        backend = "大模型" if result.backend == "provider" else "本地规则"
        self.log_panel.write(f"代码生成完成：{backend}")
        if result.warning:
            self.log_panel.write(f"[WARNING] {result.warning}")
        self.check_source()

    def _generation_failed(self, message: str) -> None:
        QMessageBox.warning(self, "生成失败", message)
        self.log_panel.write(f"生成失败：{message}")

    def _generation_finished(self) -> None:
        worker = self.generation_worker
        self.generation_worker = None
        self.generate_button.setEnabled(True)
        if worker is not None:
            worker.deleteLater()

    def generate_from_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择几何图片",
            str(self.project_root),
            "图片文件 (*.png *.jpg *.jpeg *.bmp);;所有文件 (*)",
        )
        if not path:
            return
        try:
            source = generate_code(parse_image(path))
        except (ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "图片识别失败", str(exc))
            self.log_panel.write(f"图片识别失败：{exc}")
            return
        self.source_edit.setPlainText(source)
        self.source_edit.document().setModified(True)
        self.log_panel.write(f"图片识别完成：{path}")
        self.check_source()

    def open_source(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "打开 ManimGL 场景",
            str(self.project_root),
            "Python 文件 (*.py);;所有文件 (*)",
        )
        if not path:
            return
        try:
            source = Path(path).read_text(encoding="utf-8-sig")
        except OSError as exc:
            QMessageBox.critical(self, "打开失败", str(exc))
            return
        self.source_edit.setPlainText(source)
        self.source_edit.document().setModified(False)
        self.log_panel.write(f"已打开：{path}")
        self.check_source()

    def export_source(self) -> None:
        source = self.source_edit.toPlainText()
        if not source.strip():
            QMessageBox.warning(self, "没有代码", "请先生成或输入场景代码")
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "导出 ManimGL 场景",
            str(self.project_root / "generated_scene.py"),
            "Python 文件 (*.py)",
        )
        if not path:
            return
        try:
            Path(path).write_text(source.rstrip() + "\n", encoding="utf-8")
        except OSError as exc:
            QMessageBox.critical(self, "导出失败", str(exc))
            return
        self.log_panel.write(f"源码已导出：{path}")
        self.source_edit.document().setModified(False)

    def check_source(self) -> list:
        source = self.source_edit.toPlainText()
        self._refresh_scene_names(source)
        diagnostics = check_code(source)
        if not diagnostics:
            self.log_panel.write("代码检查通过")
            return []
        for item in diagnostics:
            location = f"第 {item.line} 行" if item.line else "全局"
            self.log_panel.write(
                f"[{item.severity.upper()}] {location} {item.rule}: {item.message}"
            )
            if item.suggestion:
                self.log_panel.write(f"  建议：{item.suggestion}")
        return diagnostics

    def repair_source(self) -> None:
        original = self.source_edit.toPlainText()
        result = apply_safe_fixes(original)
        if not result.applied:
            self.log_panel.write("没有可安全自动修复的问题")
            self.check_source()
            return

        if self.isVisible():
            diff = "".join(
                difflib.unified_diff(
                    original.splitlines(keepends=True),
                    result.source.splitlines(keepends=True),
                    fromfile="修复前",
                    tofile="修复后",
                )
            )
            dialog = QMessageBox(self)
            dialog.setWindowTitle("确认安全修复")
            dialog.setIcon(QMessageBox.Icon.Question)
            dialog.setText(f"检测到 {len(result.applied)} 项可安全修复的问题，是否应用？")
            dialog.setInformativeText(
                f"修复后仍有 {len(result.remaining)} 项诊断；应用后可使用 Ctrl+Z 撤销。"
            )
            dialog.setDetailedText(diff or "没有文本差异")
            dialog.setStandardButtons(
                QMessageBox.StandardButton.Apply | QMessageBox.StandardButton.Cancel
            )
            dialog.setDefaultButton(QMessageBox.StandardButton.Apply)
            if dialog.exec() != QMessageBox.StandardButton.Apply:
                self.log_panel.write("已取消安全修复")
                return

        cursor = self.source_edit.textCursor()
        cursor.beginEditBlock()
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.insertText(result.source)
        cursor.endEditBlock()
        self.source_edit.setTextCursor(cursor)
        for fix in result.applied:
            self.log_panel.write(f"[FIXED] 第 {fix.line} 行 {fix.rule}: {fix.message}")
        self.log_panel.write("安全修复完成；可使用 Ctrl+Z 撤销")
        self.check_source()

    def repair_source_with_ai(self) -> None:
        if self.ai_repair_worker is not None and self.ai_repair_worker.isRunning():
            self.log_panel.write("AI 修复任务正在运行")
            return
        original = self.source_edit.toPlainText()
        if not original.strip():
            QMessageBox.warning(self, "没有代码", "请先生成、打开或输入待修复代码")
            return
        diagnostics = check_code(original)
        diagnostic_text = "\n".join(
            f"{item.severity} 第{item.line or '?'}行 {item.rule}: {item.message}"
            for item in diagnostics
        ) or "静态检查未发现错误，请结合渲染错误检查运行时问题"
        self.ai_repair_original = original
        self.ai_repair_worker = AIRepairWorker(
            original,
            diagnostic_text,
            self.render_output_buffer,
            environ=self._provider_environ(),
            parent=self,
        )
        self.ai_repair_worker.succeeded.connect(self._ai_repair_succeeded)
        self.ai_repair_worker.failed.connect(self._ai_repair_failed)
        self.ai_repair_worker.finished.connect(self._ai_repair_finished)
        self.ai_repair_button.setEnabled(False)
        self.log_panel.write("正在使用大模型分析并修复当前代码…")
        self.ai_repair_worker.start()

    def _ai_repair_succeeded(self, repaired: str) -> None:
        original = self.ai_repair_original
        if repaired.rstrip() == original.rstrip():
            self.log_panel.write("AI 检查完成：没有需要修改的内容")
            self.check_source()
            return
        diff = "".join(
            difflib.unified_diff(
                original.splitlines(keepends=True),
                repaired.splitlines(keepends=True),
                fromfile="AI 修复前",
                tofile="AI 修复后",
            )
        )
        if self.isVisible():
            dialog = QMessageBox(self)
            dialog.setWindowTitle("确认 AI 修复")
            dialog.setIcon(QMessageBox.Icon.Question)
            dialog.setText("AI 已生成通过安全检查的修复代码，是否应用？")
            dialog.setInformativeText("应用后将自动重新检查；可使用 Ctrl+Z 撤销。")
            dialog.setDetailedText(diff or "没有文本差异")
            dialog.setStandardButtons(
                QMessageBox.StandardButton.Apply | QMessageBox.StandardButton.Cancel
            )
            dialog.setDefaultButton(QMessageBox.StandardButton.Apply)
            if dialog.exec() != QMessageBox.StandardButton.Apply:
                self.log_panel.write("已取消 AI 修复")
                return
        cursor = self.source_edit.textCursor()
        cursor.beginEditBlock()
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.insertText(repaired)
        cursor.endEditBlock()
        self.source_edit.setTextCursor(cursor)
        self.log_panel.write("AI 修复已应用；可使用 Ctrl+Z 撤销")
        self.check_source()

    def _ai_repair_failed(self, message: str) -> None:
        QMessageBox.warning(self, "AI 修复失败", message)
        self.log_panel.write(f"AI 修复失败：{message}")

    def _ai_repair_finished(self) -> None:
        worker = self.ai_repair_worker
        self.ai_repair_worker = None
        self.ai_repair_original = ""
        self.ai_repair_button.setEnabled(True)
        if worker is not None:
            worker.deleteLater()

    def _refresh_scene_names(self, source: str) -> None:
        current = self.scene_combo.currentText()
        names = detect_scene_names(source)
        self.scene_combo.clear()
        self.scene_combo.addItems(names)
        if current in names:
            self.scene_combo.setCurrentText(current)

    def render_scene(self) -> None:
        if self.render_process.state() != QProcess.ProcessState.NotRunning:
            QMessageBox.information(self, "渲染任务", "已有渲染任务正在运行")
            return
        source = self.source_edit.toPlainText().strip()
        if not source:
            QMessageBox.warning(self, "没有代码", "请先生成或输入场景代码")
            return
        diagnostics = self.check_source()
        errors = [item for item in diagnostics if item.severity == "error"]
        if errors:
            QMessageBox.warning(self, "检查未通过", "请先修复错误，再运行预览")
            return
        scene_name = self.scene_combo.currentText().strip()
        if not scene_name:
            QMessageBox.warning(self, "没有场景", "代码中没有可运行的 Scene 子类")
            return
        python_path = Path(self.python_edit.text().strip()).expanduser()
        if not python_path.is_file():
            QMessageBox.warning(self, "Python 解释器无效", f"文件不存在：{python_path}")
            return
        environment_issues = check_render_environment(
            python_path,
            self.project_root,
            self.mode_combo.currentText(),
        )
        if environment_issues:
            message = "\n".join(f"• {item}" for item in environment_issues)
            QMessageBox.warning(self, "渲染环境检查未通过", message)
            self.log_panel.write(f"[PREFLIGHT] {message}")
            return
        self.log_panel.write("渲染环境检查通过")
        try:
            self.generated_file.parent.mkdir(parents=True, exist_ok=True)
            self.generated_file.write_text(source + "\n", encoding="utf-8")
        except OSError as exc:
            QMessageBox.critical(self, "保存失败", str(exc))
            self.log_panel.write(f"保存失败：{exc}")
            return

        self.log_panel.write(f"场景已保存：{self.generated_file}")
        mode = self.mode_combo.currentText()
        quality = self.quality_combo.currentText()
        try:
            render_args = build_render_args(mode, quality)
        except ValueError as exc:
            QMessageBox.warning(self, "渲染设置", str(exc))
            return
        self.log_panel.write(f"正在启动 ManimGL：{mode}，{quality}")
        output_name = f"gui_{scene_name}"
        self.pending_preview_path = get_preview_output_path(
            self.project_root,
            output_name,
            mode,
        )
        if self.pending_preview_path is None:
            self.preview_widget.show_message(
                "实时预览将在 ManimGL 独立窗口中显示\n"
                "选择“保存最终帧”或“导出视频”可在此处查看结果"
            )
        else:
            self.preview_widget.show_message("正在渲染，完成后将自动加载预览…")
        self.render_process.setWorkingDirectory(str(self.project_root))
        output_args = [] if self.pending_preview_path is None else [
            "--file_name",
            output_name,
        ]
        self.render_process.start(
            str(python_path.resolve()),
            [
                "-m",
                "manimlib",
                str(self.generated_file),
                scene_name,
                *render_args,
                *output_args,
            ],
        )

    def select_python_interpreter(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择 Python 解释器",
            str(Path(self.python_edit.text()).parent),
            "Python 解释器 (python.exe python);;所有文件 (*)",
        )
        if path:
            self.python_edit.setText(path)

    def open_output_directory(self) -> None:
        output = self.project_root / "videos"
        output.mkdir(parents=True, exist_ok=True)
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(output))):
            QMessageBox.warning(self, "打开失败", f"无法打开输出目录：{output}")

    def stop_render(self) -> None:
        if self.render_process.state() == QProcess.ProcessState.NotRunning:
            return
        self.log_panel.write("正在停止渲染任务…")
        self.render_process.terminate()
        QTimer.singleShot(3000, self._kill_if_running)

    def _kill_if_running(self) -> None:
        if self.render_process.state() != QProcess.ProcessState.NotRunning:
            self.render_process.kill()

    def _read_render_output(self) -> None:
        output = bytes(self.render_process.readAllStandardOutput()).decode(
            "utf-8",
            errors="replace",
        )
        if output:
            self.render_output_buffer += output
            self.log_panel.write(output)
            progress = parse_render_progress(output)
            if progress is not None:
                self.render_progress.setRange(0, 100)
                self.render_progress.setValue(progress)
                self.render_progress.setFormat(f"渲染进度 {progress}%")

    def _render_started(self) -> None:
        self.render_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.render_output_buffer = ""
        self.render_timed_out = False
        self.render_progress.setRange(0, 0)
        self.render_progress.setFormat("正在渲染…")
        self.render_timeout_timer.start(self.render_timeout_spin.value() * 1000)
        self.log_panel.write("渲染进程已启动")

    def _render_finished(self, exit_code: int, _exit_status) -> None:
        self.render_timeout_timer.stop()
        self._read_render_output()
        self.render_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        if exit_code == 0:
            self.render_progress.setRange(0, 100)
            self.render_progress.setValue(100)
            self.render_progress.setFormat("渲染完成")
            self.log_panel.write("预览运行完成")
            self._load_rendered_preview()
        else:
            self.pending_preview_path = None
            self.log_panel.write(f"渲染进程退出，代码：{exit_code}")
            diagnosis = classify_render_failure(self.render_output_buffer)
            if diagnosis:
                self.log_panel.write(f"[DIAGNOSIS] {diagnosis}")
            self.render_progress.setRange(0, 100)
            self.render_progress.setValue(0)
            self.render_progress.setFormat("渲染超时" if self.render_timed_out else "渲染失败")
            self.preview_widget.show_message("渲染失败，请查看下方日志")

    def _render_timeout(self) -> None:
        if self.render_process.state() == QProcess.ProcessState.NotRunning:
            return
        self.render_timed_out = True
        self.log_panel.write(f"[TIMEOUT] 渲染超过 {self.render_timeout_spin.value()} 秒，正在终止")
        self.stop_render()

    def _load_rendered_preview(self) -> None:
        path = self.pending_preview_path
        self.pending_preview_path = None
        if path is None:
            return
        try:
            self.preview_widget.load_media(path)
        except ValueError as exc:
            self.log_panel.write(f"[WARNING] {exc}")
            self.preview_widget.show_message("渲染已完成，但无法加载内嵌预览")
            return
        self.log_panel.write(f"已加载内嵌预览：{path}")

    def _render_error(self, error) -> None:
        self.log_panel.write(f"渲染进程错误：{error}")

    def _record_prompt(self, prompt: str) -> None:
        prompt = prompt.strip()
        if not prompt:
            return
        self.history = [prompt, *[item for item in self.history if item != prompt]][:20]
        self._refresh_history()

    def _refresh_history(self) -> None:
        self.history_combo.clear()
        self.history_combo.addItems(self.history)

    def _restore_settings(self) -> None:
        self.ai_environ = {
            "MANIM_AI_BASE_URL": str(
                self.settings.value(
                    "ai/base_url",
                    os.environ.get("MANIM_AI_BASE_URL", DEFAULT_PROVIDER_BASE_URL),
                )
            ),
            "MANIM_AI_MODEL": str(
                self.settings.value(
                    "ai/model", os.environ.get("MANIM_AI_MODEL", DEFAULT_PROVIDER_MODEL)
                )
            ),
            "MANIM_AI_API_KEY": os.environ.get("MANIM_AI_API_KEY", ""),
            "MANIM_AI_TIMEOUT": str(
                self.settings.value(
                    "ai/timeout", os.environ.get(
                        "MANIM_AI_TIMEOUT", DEFAULT_PROVIDER_TIMEOUT
                    )
                )
            ),
        }
        geometry = self.settings.value("window_geometry")
        if geometry:
            self.restoreGeometry(geometry)
        self.prompt_edit.setPlainText(str(self.settings.value("last_prompt", "")))
        self.source_edit.setPlainText(str(self.settings.value("last_source", "")))
        try:
            history = json.loads(str(self.settings.value("history", "[]")))
        except json.JSONDecodeError:
            history = []
        self.history = [str(item) for item in history if str(item).strip()][:20]
        self._refresh_history()
        self._refresh_scene_names(self.source_edit.toPlainText())
        mode = str(self.settings.value("render_mode", "实时预览"))
        quality = str(self.settings.value("render_quality", "低清 480p"))
        scene_name = str(self.settings.value("scene_name", ""))
        generation_mode = str(self.settings.value("generation_mode", "自动生成"))
        self.python_edit.setText(str(self.settings.value("python_interpreter", sys.executable)))
        self.render_timeout_spin.setValue(int(self.settings.value("render_timeout", 300)))
        if self.mode_combo.findText(mode) >= 0:
            self.mode_combo.setCurrentText(mode)
        if self.quality_combo.findText(quality) >= 0:
            self.quality_combo.setCurrentText(quality)
        if self.scene_combo.findText(scene_name) >= 0:
            self.scene_combo.setCurrentText(scene_name)
        if self.generation_mode_combo.findText(generation_mode) >= 0:
            self.generation_mode_combo.setCurrentText(generation_mode)
        self.source_edit.document().setModified(False)

    def _save_settings(self) -> None:
        self.settings.setValue("window_geometry", self.saveGeometry())
        self.settings.setValue("last_prompt", self.prompt_edit.toPlainText())
        self.settings.setValue("last_source", self.source_edit.toPlainText())
        self.settings.setValue("history", json.dumps(self.history, ensure_ascii=False))
        self.settings.setValue("render_mode", self.mode_combo.currentText())
        self.settings.setValue("render_quality", self.quality_combo.currentText())
        self.settings.setValue("scene_name", self.scene_combo.currentText())
        self.settings.setValue("generation_mode", self.generation_mode_combo.currentText())
        self.settings.setValue("python_interpreter", self.python_edit.text().strip())
        self.settings.setValue("render_timeout", self.render_timeout_spin.value())
        self.settings.sync()

    def _update_title(self, modified: bool) -> None:
        marker = " *" if modified else ""
        self.setWindowTitle(f"ManimGL 动画助手{marker}")

    def closeEvent(self, event) -> None:
        if self.generation_worker is not None and self.generation_worker.isRunning():
            QMessageBox.information(self, "代码生成", "代码正在生成，请等待任务完成后关闭")
            event.ignore()
            return
        if self.ai_repair_worker is not None and self.ai_repair_worker.isRunning():
            QMessageBox.information(self, "AI 修复", "代码正在修复，请等待任务完成后关闭")
            event.ignore()
            return
        if self.render_process.state() != QProcess.ProcessState.NotRunning:
            self.stop_render()
        if self.source_edit.document().isModified():
            answer = QMessageBox.question(
                self,
                "尚未导出",
                "代码有未导出的修改，仍要关闭吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self._save_settings()
        event.accept()
