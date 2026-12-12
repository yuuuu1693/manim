import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from manimlib.gui.main_window import MainWindow
except ImportError:
    QSettings = None


@unittest.skipIf(QSettings is None, "PySide6 is not installed")
class GUIWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_safe_repair_updates_editor_and_supports_undo(self):
        source = """from manimlib import *

class DemoScene(Scene):
    def construct(self):
        circle = Circle()
        self.add(circel)
"""
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(
                str(Path(directory, "settings.ini")),
                QSettings.Format.IniFormat,
            )
            window = MainWindow(settings=settings)
            window.source_edit.setPlainText(source)
            window.repair_source()
            self.assertIn("self.add(circle)", window.source_edit.toPlainText())
            window.source_edit.undo()
            self.assertEqual(window.source_edit.toPlainText(), source)
            window.source_edit.document().setModified(False)
            window.close()

    def test_ai_repair_button_is_available(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(
                str(Path(directory, "settings.ini")),
                QSettings.Format.IniFormat,
            )
            window = MainWindow(settings=settings)
            self.assertEqual(window.ai_repair_button.text(), "AI 修复")
            self.assertIn("大模型", window.ai_repair_button.toolTip())
            window.source_edit.document().setModified(False)
            window.close()

    def test_local_generation_runs_in_background_worker(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(
                str(Path(directory, "settings.ini")),
                QSettings.Format.IniFormat,
            )
            window = MainWindow(settings=settings)
            window.generation_mode_combo.setCurrentText("本地规则")
            window.prompt_edit.setPlainText("画一个红色圆形")
            window.generate_source()
            worker = window.generation_worker
            self.assertIsNotNone(worker)
            self.assertTrue(worker.wait(5000))
            self.app.processEvents()
            self.assertIn("Circle().set_color(RED)", window.source_edit.toPlainText())
            self.assertTrue(window.generate_button.isEnabled())
            window.source_edit.document().setModified(False)
            window.close()

    def test_provider_settings_persist_without_api_key(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(
                str(Path(directory, "settings.ini")),
                QSettings.Format.IniFormat,
            )
            window = MainWindow(settings=settings)
            window.ai_environ = {
                "MANIM_AI_BASE_URL": "https://example.test/v1",
                "MANIM_AI_MODEL": "demo-model",
                "MANIM_AI_API_KEY": "top-secret",
                "MANIM_AI_TIMEOUT": "15",
            }
            window._save_provider_settings()
            settings.sync()
            self.assertEqual(settings.value("ai/model"), "demo-model")
            self.assertEqual(settings.value("ai/timeout"), "15")
            self.assertIsNone(settings.value("ai/api_key"))
            persisted = {key: settings.value(key) for key in settings.allKeys()}
            self.assertNotIn("top-secret", persisted.values())
            window.source_edit.document().setModified(False)
            window.close()

    def test_ai_settings_use_standard_tokenhub_defaults(self):
        from manimlib.gui.ai_settings_dialog import AISettingsDialog

        dialog = AISettingsDialog()
        values = dialog.provider_environ()
        self.assertEqual(
            values["MANIM_AI_BASE_URL"],
            "https://tokenhub.tencentmaas.com/v1",
        )
        self.assertEqual(values["MANIM_AI_MODEL"], "glm-5.4")
        self.assertEqual(values["MANIM_AI_TIMEOUT"], "60")
        self.assertEqual(dialog.test_button.text(), "测试连接")
        dialog.close()

    def test_render_settings_persist_interpreter_and_timeout(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory, "settings.ini")), QSettings.Format.IniFormat)
            window = MainWindow(settings=settings)
            window.python_edit.setText(os.sys.executable)
            window.render_timeout_spin.setValue(45)
            window._save_settings()
            settings.sync()
            self.assertEqual(settings.value("python_interpreter"), os.sys.executable)
            self.assertEqual(int(settings.value("render_timeout")), 45)
            window.source_edit.document().setModified(False)
            window.close()

    def test_preview_widget_loads_rendered_image(self):
        from PySide6.QtGui import QColor, QImage
        from manimlib.gui.preview_widget import PreviewWidget

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "frame.png")
            image = QImage(80, 60, QImage.Format.Format_RGB32)
            image.fill(QColor("red"))
            self.assertTrue(image.save(str(path)))
            widget = PreviewWidget()
            widget.resize(320, 240)
            widget.load_media(path)
            self.assertEqual(widget.current_path, path.resolve())
            self.assertIsNotNone(widget.current_pixmap)
            self.assertFalse(widget.play_button.isEnabled())
            widget.close()

    def test_preview_widget_plays_video_frames(self):
        import cv2
        import numpy as np
        from manimlib.gui.preview_widget import PreviewWidget

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "preview.avi")
            writer = cv2.VideoWriter(
                str(path),
                cv2.VideoWriter_fourcc(*"MJPG"),
                10,
                (64, 48),
            )
            if not writer.isOpened():
                self.skipTest("OpenCV video writer is unavailable")
            for value in (40, 120, 220):
                writer.write(np.full((48, 64, 3), value, dtype=np.uint8))
            writer.release()

            widget = PreviewWidget()
            widget.resize(320, 240)
            widget.load_media(path)
            self.assertTrue(widget.play_button.isEnabled())
            self.assertTrue(widget.timer.isActive())
            self.assertIsNotNone(widget.current_pixmap)
            widget.toggle_playback()
            self.assertFalse(widget.timer.isActive())
            widget.close()


if __name__ == "__main__":
    unittest.main()
