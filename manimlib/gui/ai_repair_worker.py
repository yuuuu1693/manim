from __future__ import annotations

from collections.abc import Mapping

from PySide6.QtCore import QThread, Signal

from manimlib.ai import ProviderError, repair_scene_source


class AIRepairWorker(QThread):
    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        source: str,
        diagnostics: str,
        render_error: str,
        environ: Mapping[str, str] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.source = source
        self.diagnostics = diagnostics
        self.render_error = render_error
        self.environ = dict(environ) if environ is not None else None

    def run(self) -> None:
        try:
            repaired = repair_scene_source(
                self.source,
                diagnostics=self.diagnostics,
                render_error=self.render_error,
                environ=self.environ,
            )
        except (ProviderError, ValueError) as exc:
            self.failed.emit(str(exc))
            return
        except Exception:
            self.failed.emit("AI 修复过程发生未预期错误，请检查配置后重试")
            return
        self.succeeded.emit(repaired)
