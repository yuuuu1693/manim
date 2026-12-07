from __future__ import annotations

import os
import shutil
import subprocess
import sys
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class RenderRequest:
    script: Path
    scene: str
    python: Path = field(default_factory=lambda: Path(sys.executable))
    extra_args: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        script = Path(self.script).expanduser().resolve()
        python = Path(self.python).expanduser().resolve()
        object.__setattr__(self, "script", script)
        object.__setattr__(self, "python", python)
        if not script.is_file():
            raise ValueError(f"场景文件不存在：{script}")
        if not python.is_file():
            raise ValueError(f"Python 解释器不存在：{python}")
        if not self.scene.isidentifier():
            raise ValueError(f"场景类名称无效：{self.scene!r}")

    def command(self) -> list[str]:
        return [
            str(self.python),
            "-m",
            "manimlib",
            str(self.script),
            self.scene,
            *self.extra_args,
        ]


class RenderController:
    """Small process boundary that can be used without importing PySide6."""

    def __init__(self) -> None:
        self.process: subprocess.Popen[str] | None = None

    def start(self, request: RenderRequest) -> subprocess.Popen[str]:
        if self.process is not None and self.process.poll() is None:
            raise RuntimeError("已有渲染任务正在运行")
        env = os.environ.copy()
        project_root = _find_project_root(request.script.parent)
        if project_root is not None:
            existing = env.get("PYTHONPATH")
            env["PYTHONPATH"] = str(project_root) + (
                os.pathsep + existing if existing else ""
            )
        self.process = subprocess.Popen(
            request.command(),
            cwd=project_root or request.script.parent,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return self.process

    def stop(self) -> bool:
        if self.process is None or self.process.poll() is not None:
            return False
        self.process.terminate()
        return True


def _find_project_root(start: Path) -> Path | None:
    for candidate in (start, *start.parents):
        if (candidate / "manimlib").is_dir():
            return candidate
    return None


QUALITY_FLAGS = {
    "低清 480p": "-l",
    "中清 720p": "-m",
    "高清 1080p": "--hd",
}


def build_render_args(mode: str, quality: str) -> list[str]:
    """Translate user-facing render settings into ManimGL CLI arguments."""
    if mode == "实时预览":
        return []
    try:
        quality_flag = QUALITY_FLAGS[quality]
    except KeyError as exc:
        raise ValueError(f"未知渲染质量：{quality}") from exc
    if mode == "保存最终帧":
        return ["-s", "-w", quality_flag]
    if mode == "导出视频":
        return ["-w", quality_flag]
    raise ValueError(f"未知渲染模式：{mode}")


def check_render_environment(
    python: str | Path,
    project_root: str | Path,
    mode: str,
    timeout: float = 8,
) -> list[str]:
    """Return actionable blocking issues before starting an expensive render."""
    python_path = Path(python).expanduser()
    root = Path(project_root).resolve()
    if not python_path.is_file():
        return [f"Python 解释器不存在：{python_path}"]
    try:
        result = subprocess.run(
            [
                str(python_path.resolve()),
                "-c",
                "import importlib.util, sys; "
                "assert importlib.util.find_spec('manimlib') is not None; "
                "print(sys.executable)",
            ],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [f"无法启动所选 Python 解释器：{exc}"]
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        summary = detail[-1] if detail else "未知导入错误"
        return [f"所选 Python 无法导入 manimlib：{summary}"]
    if mode == "导出视频" and shutil.which("ffmpeg") is None:
        return ["导出视频需要 FFmpeg，但当前 PATH 中未找到 ffmpeg。"]
    try:
        generated = root / "generated"
        generated.mkdir(parents=True, exist_ok=True)
        if not os.access(generated, os.W_OK):
            return [f"生成目录不可写：{generated}"]
    except OSError as exc:
        return [f"无法创建生成目录：{exc}"]
    return []


def get_preview_output_path(
    project_root: str | Path,
    file_name: str,
    mode: str,
) -> Path | None:
    """Return the deterministic output path used by GUI renders."""
    if not file_name or Path(file_name).name != file_name:
        raise ValueError("预览输出名称无效")
    if mode == "实时预览":
        return None
    suffixes = {"保存最终帧": ".png", "导出视频": ".mp4"}
    try:
        suffix = suffixes[mode]
    except KeyError as exc:
        raise ValueError(f"未知渲染模式：{mode}") from exc
    return Path(project_root).resolve() / "videos" / f"{file_name}{suffix}"


def classify_render_failure(output: str) -> str | None:
    """Return a concise actionable diagnosis for common render failures."""
    text = output.lower()
    rules = (
        (("ffmpeg", "ffprobe"), "未检测到可用的 FFmpeg，请安装 FFmpeg 并加入 PATH。"),
        (("latex", "texlive", "xelatex", "dvisvgm"), "LaTeX/TeX Live 不可用，请检查安装目录和 PATH。"),
        (("opengl", "glfw", "moderngl", "egl"), "OpenGL 初始化失败，请更新显卡驱动或检查远程桌面环境。"),
        (("no module named", "modulenotfounderror"), "当前 Python 解释器缺少项目依赖，请在该环境中安装项目及 GUI 依赖。"),
        (("permissionerror", "access is denied"), "输出文件或目录没有写入权限，请更换输出位置或关闭占用文件的程序。"),
        (("memoryerror", "out of memory"), "渲染内存不足，请降低质量、减少对象或关闭其他占用资源的程序。"),
    )
    for needles, message in rules:
        if any(needle in text for needle in needles):
            return message
    return None


def parse_render_progress(output: str) -> int | None:
    """Extract a bounded percentage from common progress-bar output."""
    matches = re.findall(r"(?<!\d)(100|[1-9]?\d(?:\.\d+)?)%", output)
    if not matches:
        return None
    return max(0, min(100, round(float(matches[-1]))))
