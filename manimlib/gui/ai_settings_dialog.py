from __future__ import annotations

from collections.abc import Mapping

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from manimlib.ai.provider import (
    DEFAULT_PROVIDER_BASE_URL,
    DEFAULT_PROVIDER_MODEL,
    DEFAULT_PROVIDER_TIMEOUT,
    OpenAICompatibleProvider,
    ProviderConfig,
    ProviderError,
)


class ProviderTestWorker(QThread):
    """Verify provider credentials without blocking the GUI thread."""

    succeeded = Signal()
    failed = Signal(str)

    def __init__(self, config: ProviderConfig, parent=None) -> None:
        super().__init__(parent)
        self.config = config

    def run(self) -> None:
        try:
            OpenAICompatibleProvider(self.config).generate_spec("画一个蓝色圆")
        except (ProviderError, ValueError) as exc:
            self.failed.emit(str(exc))
            return
        except Exception:
            self.failed.emit("连接测试发生未预期错误，请检查网络后重试")
            return
        self.succeeded.emit()


class AISettingsDialog(QDialog):
    """Edit provider settings without persisting the API key to disk."""

    def __init__(
        self,
        values: Mapping[str, str] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("大模型配置")
        self.setMinimumWidth(480)
        current = dict(values or {})

        layout = QVBoxLayout(self)
        notice = QLabel("API 密钥只保留在本次软件运行期间，不会写入配置文件。")
        notice.setWordWrap(True)
        layout.addWidget(notice)

        form = QFormLayout()
        self.base_url_edit = QLineEdit(
            current.get("MANIM_AI_BASE_URL", DEFAULT_PROVIDER_BASE_URL)
        )
        self.model_edit = QLineEdit(current.get("MANIM_AI_MODEL", DEFAULT_PROVIDER_MODEL))
        self.api_key_edit = QLineEdit(current.get("MANIM_AI_API_KEY", ""))
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("仅保存在内存中")
        self.timeout_edit = QLineEdit(current.get("MANIM_AI_TIMEOUT", DEFAULT_PROVIDER_TIMEOUT))
        form.addRow("API 地址", self.base_url_edit)
        form.addRow("模型名称", self.model_edit)
        form.addRow("API 密钥", self.api_key_edit)
        form.addRow("超时（秒）", self.timeout_edit)
        hint = QLabel(
            "腾讯云 TokenHub 标准 API：地址填写 https://tokenhub.tencentmaas.com/v1，"
            "模型填写 glm-5.4。请从调用示例复制完整密钥，不要复制列表中的隐藏文本。"
        )
        hint.setWordWrap(True)
        form.addRow("配置提示", hint)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        self.test_button = QPushButton("测试连接")
        buttons.addButton(self.test_button, QDialogButtonBox.ButtonRole.ActionRole)
        self.test_button.clicked.connect(self._test_connection)
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.test_status = QLabel("")
        self.test_status.setWordWrap(True)
        layout.addWidget(self.test_status)
        self.test_worker: ProviderTestWorker | None = None

    def provider_environ(self) -> dict[str, str]:
        return {
            "MANIM_AI_BASE_URL": self.base_url_edit.text().strip(),
            "MANIM_AI_MODEL": self.model_edit.text().strip(),
            "MANIM_AI_API_KEY": self.api_key_edit.text().strip(),
            "MANIM_AI_TIMEOUT": self.timeout_edit.text().strip(),
        }

    def _validate_and_accept(self) -> None:
        config = self._validated_config()
        if config is None:
            return
        self.accept()

    def _validated_config(self) -> ProviderConfig | None:
        try:
            config = ProviderConfig.from_env(self.provider_environ())
        except ProviderError as exc:
            QMessageBox.warning(self, "配置无效", str(exc))
            return
        if config is None:
            QMessageBox.warning(self, "配置不完整", "请填写模型名称和 API 密钥")
            return None
        return config

    def _test_connection(self) -> None:
        if self.test_worker is not None and self.test_worker.isRunning():
            return
        config = self._validated_config()
        if config is None:
            return
        self.test_button.setEnabled(False)
        self.test_status.setText("正在连接模型服务…")
        self.test_worker = ProviderTestWorker(config, self)
        self.test_worker.succeeded.connect(self._test_succeeded)
        self.test_worker.failed.connect(self._test_failed)
        self.test_worker.finished.connect(lambda: self.test_button.setEnabled(True))
        self.test_worker.start()

    def _test_succeeded(self) -> None:
        self.test_status.setText("连接成功，可以保存并使用大模型模式。")
        QMessageBox.information(self, "连接成功", "API 地址、模型和密钥验证通过")

    def _test_failed(self, message: str) -> None:
        self.test_status.setText(f"连接失败：{message}")
        QMessageBox.warning(self, "连接失败", message)
