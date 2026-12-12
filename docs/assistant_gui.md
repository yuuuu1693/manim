# ManimGL Animation Assistant

The optional desktop assistant adds natural-language scene generation, image
recognition, static checks, code editing, and render controls without changing
ManimGL's core rendering modules.

## Installation

From the repository root, create or activate a Python 3.10+ environment and run:

    python -m pip install -e ".[gui]"

The GUI dependency group installs PySide6 Essentials and OpenCV. FFmpeg remains
required for MP4 export.

## Optional model provider

The default **自动生成** mode remains fully offline when no provider is configured.
To enable any OpenAI-compatible chat-completions endpoint, set environment
variables before launching the GUI (never commit API keys to the repository):

    $env:MANIM_AI_API_KEY="your-api-key"
    $env:MANIM_AI_MODEL="glm-5.4"
    $env:MANIM_AI_BASE_URL="https://tokenhub.tencentmaas.com/v1"
    $env:MANIM_AI_TIMEOUT="60"

Alternatively, click **AI 配置** in the application. The API address, model,
and timeout are saved for later launches. The API key uses a masked field and
is kept in memory only for the current launch; it is never written to QSettings.
Use **测试连接** before saving. Copy the full API key from the provider's call
example; the masked key shown in a key list cannot authenticate requests.

Use **本地规则** to force deterministic offline generation or **大模型** to
require the configured provider. Provider output is accepted only after syntax,
Scene, static-error, import, and dangerous-call validation. In automatic mode,
invalid model code is returned to the provider once with the validation error for
automatic repair. If the repair still fails, automatic mode falls back to local
rules and shows the reason in the log.

The provider requests a strict JSON `SceneSpec` by default. The response is
validated against supported object/action types and references, then converted
to Python by local deterministic templates. Authentication, quota/rate-limit,
timeout, network, configuration, server, and invalid-response failures are
reported separately. Local-rule mode does not require an API key.

## Start the application

    python run_gui.py

Example prompts:

    在左侧画一个红色圆形，让圆形向右移动持续2秒
    绘制函数 y=sin(x) 的图像
    创建文字“Hello Manim”，让文字变为蓝色
    创建一个蓝色圆点，让圆点向右上移动2个单位持续3秒然后淡出

Offline templates support circles, squares, triangles, rectangles, ellipses,
dots, lines, arrows, annuli, text, axes, and function graphs. Supported actions include
creation, fade-in/out, movement in eight directions, rotation, scaling, color
changes, and timed waits.

Deterministic composition rules also support a square inscribed in a circle,
percentage-based overlap, automatic tangency, centering a shape inside an
annulus, and grouping multiple shapes so that movement and scaling apply to the
whole composition.

Example composition prompts:

    创建一个圆和一个正方形，让正方形内接圆
    创建一个圆和一个正方形，让两个图形按50%重叠
    创建一个圆和一个正方形，让两个图形相切
    创建一个圆环和一个正方形，让它们自动居中组合
    创建一个圆和一个正方形，将两个图形作为一个整体向右移动2个单位并缩放2倍
    创建一个三边长为3、4、5的紫色不规则三角形并旋转
    创建一个蓝色四棱锥并旋转

Irregular triangles can use a built-in scalene shape or three explicit side
lengths. Triangular and square pyramids are assembled from polygon faces and
automatically use a `ThreeDScene` camera orientation.

The application can generate and check source code, recognize basic geometric
images, open or export Python scenes, select a Scene subclass, preview the
animation, save a final PNG frame, or export an MP4 file. Saved PNG frames and
MP4 videos are loaded into the embedded preview panel; videos include
play/pause/replay controls.

The render toolbar can select the exact Python interpreter used to launch
ManimGL and configure a 10–3600 second timeout. Rendering shows an indeterminate
busy state or a parsed percentage when the process reports one. Timeout stops
the process safely, and common FFmpeg, LaTeX, OpenGL, missing-module,
permission, and out-of-memory failures receive actionable diagnostics. The
interpreter path and timeout are restored on the next launch.

Static checks report syntax errors, unsafe dynamic execution and indirect access
to dangerous Python built-ins, invalid animation
calls, undefined variables, variables used before assignment, and unused
parameters. Each diagnostic includes a repair suggestion in the GUI log.
The **安全修复** action can correct a unique, high-confidence local-variable typo
and replace an empty `self.play()` with `pass`; all edits remain undoable with
Ctrl+Z. Ambiguous or semantic changes are deliberately left for manual review.

The separate **AI 修复** action sends the current editor source, static
diagnostics, and the most recent render output to the configured model only
when the user explicitly clicks it. Model repairs run in a background thread,
must pass the same syntax, Scene, import, dangerous-call, and static-error
validation gates as generated code, and are shown as a diff before the user
chooses whether to apply them. Applied AI repairs are also undoable with Ctrl+Z.
The API key and source are never written to the settings file by this workflow.

## Current limitations

- Offline generation supports a deterministic subset; broader requests require
  a separately configured OpenAI-compatible provider.
- Image recognition is intended for clear, non-overlapping circles, squares,
  and triangles on a light background. Detected pixel centers are mapped to
  continuous Manim coordinates and contour widths are preserved proportionally;
  this avoids collapsing several objects onto the same LEFT/RIGHT/UP/DOWN anchor.
- Interactive real-time preview uses ManimGL's external GPU window; rendered
  PNG and MP4 results are displayed inside Qt.
- Static checks cover common unsafe and invalid patterns but are not a complete
  Python type checker.

## Tests

    python -m unittest discover -s tests -p "test_*.py" -v
