from __future__ import annotations

import threading
import tkinter as tk
from tkinter import messagebox

import desktop_ui as ui
from desktop_design_tokens import LAYOUT, font
from desktop_hooks import register_after_build_ui_hook, register_desktop_presenter, show_desktop_presenter
from ffmpeg_manager import existing_managed_ffmpeg
from managed_tool_actions import ManagedToolActionRequest, perform_managed_tool_action
from tool_manager import invalidate_tool_inventory, tool_inventory
from tool_sources import trusted_ffmpeg_source_available


def _window_exists(window: tk.Misc | None) -> bool:
    if window is None:
        return False
    try:
        return bool(window.winfo_exists())
    except tk.TclError:
        return False


def _source_label(value: object) -> str:
    return {
        "managed": "托管版本",
        "bundled": "随包版本",
        "system": "系统版本",
        "unavailable": "不可用",
    }.get(str(value or ""), str(value or "—"))


def _version_label(value: object) -> str:
    text = str(value or "").strip()
    return text if text else "—"


def _gallery_action_from_inventory(inventory: dict[str, object]) -> str:
    return "update" if bool(inventory.get("galleryDlReady")) else "install"


def _gallery_action_label(inventory: dict[str, object]) -> str:
    return "更新 gallery-dl" if _gallery_action_from_inventory(inventory) == "update" else "安装 gallery-dl"


def _show_tools(window, engine_module) -> None:
    existing = getattr(window, "_tools_window", None)
    if _window_exists(existing):
        existing.deiconify()
        existing.lift()
        return

    dialog = tk.Toplevel(window)
    window._tools_window = dialog
    dialog.title("工具管理 · Galaxy Local Engine")
    dialog.geometry(f"{min(900, dialog.winfo_screenwidth() - 40)}x{min(760, dialog.winfo_screenheight() - 90)}")
    dialog.minsize(680, 460)
    dialog.configure(bg=ui.BG)
    dialog.transient(window)

    shell = tk.Frame(dialog, bg=ui.BG, padx=LAYOUT["panel"], pady=LAYOUT["section"])
    shell.pack(fill="both", expand=True)
    ui._label(shell, "工具管理", size="title", weight="bold", bg=ui.BG).pack(anchor="w")
    # The explanations scroll with the tools; at high DPI the heading and
    # three footer actions must not consume the entire compact viewport.
    from desktop_native_v17 import _scroll_surface
    viewport, content = _scroll_surface(shell, bg=ui.BG, padding=0)
    viewport.pack(fill="both", expand=True)
    intro = ui._label(
        content,
        "本地刷新不联网；在线操作须手动触发",
        size="body_sm",
        color=ui.MUTED,
        bg=ui.BG,
        wraplength=680,
        justify="left",
        anchor="w",
    )
    intro.pack(fill="x", anchor="w", pady=(LAYOUT["micro"], LAYOUT["content"]))
    card = tk.Frame(content, bg=ui.PANEL, padx=LAYOUT["section"], pady=LAYOUT["content"], highlightthickness=1, highlightbackground=ui.BORDER)
    card.pack(fill="both", expand=True)

    ytdlp_source_var = tk.StringVar(value="—")
    ytdlp_version_var = tk.StringVar(value="—")
    ffmpeg_source_var = tk.StringVar(value="—")
    ffmpeg_version_var = tk.StringVar(value="—")
    ffmpeg_unchecked = "尚未检查在线 FFmpeg 更新。"
    ffmpeg_unavailable = "当前平台尚未配置经过审核的 FFmpeg 在线构建源。"
    ffmpeg_update_var = tk.StringVar(value=ffmpeg_unchecked)
    gallery_source_var = tk.StringVar(value="—")
    gallery_version_var = tk.StringVar(value="—")
    gallery_update_var = tk.StringVar(value="尚未检查 gallery-dl 更新。")
    operation_var = tk.StringVar(value="")

    def tool_row(title: str, source_var: tk.StringVar, version_var: tk.StringVar) -> None:
        row = tk.Frame(card, bg=ui.PANEL)
        row.pack(fill="x", pady=(0, LAYOUT["inline"]))
        left = tk.Frame(row, bg=ui.PANEL)
        left.pack(side="left", fill="x", expand=True)
        ui._label(left, title, size="title_sm", weight="bold").pack(anchor="w")
        version_label = ui._label(
            left,
            variable=version_var,
            size="body_sm",
            color=ui.MUTED,
            wraplength=560,
            justify="left",
            anchor="w",
        )
        version_label.pack(fill="x", anchor="w", pady=(LAYOUT["micro"], 0))

        def wrap_version(event):
            width = max(1, event.width - 4)
            if int(version_label.cget("wraplength")) != width:
                version_label.configure(wraplength=width)
        left.bind("<Configure>", wrap_version, add="+")
        badge = tk.Label(
            row,
            textvariable=source_var,
            font=font("body_sm"),
            bg=ui.PANEL_2,
            fg=ui.MUTED,
            padx=LAYOUT["inline"],
            pady=LAYOUT["micro"],
            bd=0,
        )
        badge.pack(before=left, side="right", padx=(LAYOUT["content"], 0), anchor="n")

    def layout_actions(frame, buttons):
        # Keep each action adjacent to its owner tool at a readable natural
        # width. Reflow on the actual measured button widths (including DPI
        # and labels), not a hard-coded breakpoint or giant equal-sized tiles.
        columns = 0
        gap = LAYOUT["inline"]

        def reflow(event=None):
            nonlocal columns
            width = event.width if event is not None and event.widget == frame else frame.winfo_width()
            widths = [button.winfo_reqwidth() for button in buttons]
            desired = 1
            for count in range(len(buttons), 1, -1):
                needed = sum(max(widths[col::count]) + gap for col in range(count))
                if needed <= width:
                    desired = count
                    break
            if desired == columns:
                return
            columns = desired
            for index, button in enumerate(buttons):
                button.grid(row=index // columns, column=index % columns, sticky="w",
                            padx=(0, gap), pady=(0, LAYOUT["micro"]))

        frame.bind("<Configure>", reflow, add="+")
        for button in buttons:
            button.bind("<Configure>", reflow, add="+")
        reflow()

    tool_row("yt-dlp", ytdlp_source_var, ytdlp_version_var)
    ytdlp_actions = tk.Frame(card, bg=ui.PANEL)
    ytdlp_actions.pack(fill="x")
    update_button = ui.ActionButton(ytdlp_actions, text="更新 yt-dlp", command=lambda: update_ytdlp(), kind="secondary", compact=True)
    reset_button = ui.ActionButton(ytdlp_actions, text="恢复随包 yt-dlp", command=lambda: reset_ytdlp(), kind="ghost", compact=True)
    layout_actions(ytdlp_actions, (update_button, reset_button))
    ui._divider(card).pack(fill="x", pady=LAYOUT["content"])
    tool_row("FFmpeg", ffmpeg_source_var, ffmpeg_version_var)

    ffmpeg_actions = tk.Frame(card, bg=ui.PANEL)
    ffmpeg_actions.pack(fill="x", pady=(0, 7))
    ffmpeg_check_button = ui.ActionButton(ffmpeg_actions, text="检查 FFmpeg 更新", command=lambda: check_ffmpeg(), kind="secondary", compact=True)
    ffmpeg_online_button = ui.ActionButton(ffmpeg_actions, text="在线安装 / 更新 FFmpeg", command=lambda: install_ffmpeg_online(), kind="secondary", compact=True)
    ffmpeg_seed_button = ui.ActionButton(ffmpeg_actions, text="从随包创建托管副本", command=lambda: seed_ffmpeg(), kind="secondary", compact=True)
    ffmpeg_reset_button = ui.ActionButton(ffmpeg_actions, text="恢复随包 FFmpeg", command=lambda: reset_ffmpeg(), kind="ghost", compact=True)
    layout_actions(ffmpeg_actions, (ffmpeg_check_button, ffmpeg_online_button, ffmpeg_seed_button, ffmpeg_reset_button))
    ui._label(
        card,
        variable=ffmpeg_update_var,
        size="body_sm",
        color=ui.CYAN,
        wraplength=780,
        justify="left",
        anchor="w",
    ).pack(fill="x", anchor="w", pady=(2, 7))
    ui._divider(card).pack(fill="x", pady=LAYOUT["content"])
    tool_row("gallery-dl（可选）", gallery_source_var, gallery_version_var)
    gallery_actions = tk.Frame(card, bg=ui.PANEL)
    gallery_actions.pack(fill="x", pady=(0, 7))
    gallery_check_button = ui.ActionButton(gallery_actions, text="检查 gallery-dl 更新", command=lambda: check_gallery_dl(), kind="secondary", compact=True)
    gallery_online_button = ui.ActionButton(gallery_actions, text="安装 gallery-dl", command=lambda: install_or_update_gallery_dl(), kind="secondary", compact=True)
    gallery_remove_button = ui.ActionButton(gallery_actions, text="移除 gallery-dl", command=lambda: remove_gallery_dl(), kind="ghost", compact=True)
    layout_actions(gallery_actions, (gallery_check_button, gallery_online_button, gallery_remove_button))
    ui._label(
        card,
        variable=gallery_update_var,
        size="body_sm",
        color=ui.CYAN,
        wraplength=780,
        justify="left",
        anchor="w",
    ).pack(fill="x", anchor="w", pady=(2, 7))
    operation_label = ui._label(
        card,
        variable=operation_var,
        size="body_sm",
        color=ui.CYAN,
        wraplength=780,
        justify="left",
        anchor="w",
    )
    details_rule = ui._divider(card)
    details_rule.pack(fill="x", pady=LAYOUT["content"])

    def show_operation(*_args):
        if operation_var.get():
            operation_label.pack(before=details_rule, fill="x", pady=(LAYOUT["inline"], 0))
        else:
            operation_label.pack_forget()

    operation_var.trace_add("write", show_operation)
    ui._label(card, "详细说明", size="title_sm", weight="bold").pack(anchor="w")
    ui._label(card, "普通启动、刷新和下载不会联网检查工具。只有你主动点击检查或安装/更新时，Galaxy 才访问经过审核的工具源。yt-dlp / FFmpeg 可恢复发行包基线；gallery-dl 是可选托管工具，可随时移除回未安装状态。",
              size="body_sm", color=ui.MUTED, wraplength=780, justify="left", anchor="w").pack(fill="x", pady=(LAYOUT["micro"], LAYOUT["content"]))
    ui._label(card, "yt-dlp", size="body_sm", weight="bold").pack(anchor="w")
    ui._label(
        card,
        "yt-dlp 更新会先创建用户目录托管副本，再调用 yt-dlp 官方自更新机制。所有工具动作都由用户显式触发，并统一经过 Managed Tool Action Contract；Galaxy 不在后台自动检查或替换工具。",
        size="caption",
        color=ui.MUTED,
        wraplength=780,
        justify="left",
        anchor="w",
    ).pack(fill="x", anchor="w")
    ui._label(card, "FFmpeg", size="body_sm", weight="bold").pack(anchor="w", pady=(LAYOUT["content"], LAYOUT["micro"]))
    ui._label(
        card,
        "检查更新只读取可信 provider 的发布元数据，不下载 FFmpeg。在线安装才下载构建，并在 staging 内校验来源、SHA-256、归档布局、资源上限、ffmpeg/ffprobe 可执行性与本地来源元数据，全部通过后才原子替换。",
        size="caption",
        color=ui.MUTED,
        wraplength=780,
        justify="left",
        anchor="w",
    ).pack(fill="x", anchor="w", pady=(0, 3))
    ui._label(
        card,
        "离线兜底：不联网，只把发行包内已验证的 FFmpeg 复制到 runtime/tools。随包种子没有在线 release identity，因此检查更新时会明确显示“无法精确比较”，不会猜测版本顺序。",
        size="caption",
        color=ui.MUTED,
        wraplength=780,
        justify="left",
        anchor="w",
    ).pack(fill="x", anchor="w", pady=(0, 9))

    ui._label(card, "gallery-dl", size="body_sm", weight="bold").pack(anchor="w", pady=(LAYOUT["inline"], LAYOUT["micro"]))
    ui._label(
        card,
        "gallery-dl 只从固定 PyPI 项目元数据解析稳定版通用 wheel。安装/更新会校验 PyPI SHA-256、包元数据、解压预算与 Galaxy provenance 后再原子替换；移除只删除 runtime/tools 下的托管副本。",
        size="caption",
        color=ui.MUTED,
        wraplength=780,
        justify="left",
        anchor="w",
    ).pack(fill="x", anchor="w", pady=(0, 9))

    footer = tk.Frame(shell, bg=ui.BG)
    footer.pack(before=viewport, side="bottom", fill="x", pady=(LAYOUT["content"], 0))
    footer_var = tk.StringVar(value="本地工具与版本")
    ui._label(footer, variable=footer_var, size="body_sm", bg=ui.BG, color=ui.MUTED).pack(side="left")
    refresh_button = ui.ActionButton(footer, text="刷新本地状态", command=lambda: refresh(), kind="primary", compact=True)
    refresh_button.pack(side="right")

    def refresh(*, force: bool = True) -> None:
        inventory = tool_inventory(engine_module, refresh=force)
        ytdlp_source_var.set(_source_label(inventory.get("ytDlpSource")))
        ytdlp_version_var.set(_version_label(inventory.get("ytDlpVersion")))
        ffmpeg_source_var.set(_source_label(inventory.get("ffmpegSource")))
        ffmpeg_version_var.set(_version_label(inventory.get("ffmpegVersion")))
        gallery_source_var.set(_source_label(inventory.get("galleryDlSource")))
        gallery_version_var.set(_version_label(inventory.get("galleryDlVersion")))
        gallery_online_button.configure(text=_gallery_action_label(inventory))

        if inventory.get("managedYtDlpReady"):
            reset_button.state(["!disabled"])
        else:
            reset_button.state(["disabled"])

        managed_ready = existing_managed_ffmpeg(engine_module) is not None
        if managed_ready:
            ffmpeg_seed_button.state(["disabled"])
            ffmpeg_reset_button.state(["!disabled"])
        else:
            ffmpeg_seed_button.state(["!disabled"])
            ffmpeg_reset_button.state(["disabled"])

        online_ffmpeg_ready = trusted_ffmpeg_source_available()
        if online_ffmpeg_ready:
            if ffmpeg_update_var.get() == ffmpeg_unavailable:
                ffmpeg_update_var.set(ffmpeg_unchecked)
            ffmpeg_check_button.state(["!disabled"])
            ffmpeg_online_button.state(["!disabled"])
        else:
            ffmpeg_check_button.state(["disabled"])
            ffmpeg_online_button.state(["disabled"])
            ffmpeg_update_var.set(ffmpeg_unavailable)

        gallery_check_button.state(["!disabled"])
        gallery_online_button.state(["!disabled"])
        if inventory.get("galleryDlReady"):
            gallery_remove_button.state(["!disabled"])
        else:
            gallery_remove_button.state(["disabled"])

        # One contextual emphasis: installing a missing tool is more useful
        # than re-reading inventory. The optional gallery-dl label makes
        # clear that this action is not required for ordinary use.
        missing_ffmpeg = online_ffmpeg_ready and inventory.get("ffmpegSource") in {"unavailable", None, ""}
        missing_gallery = not inventory.get("galleryDlReady")
        ffmpeg_online_button.set_kind("primary" if missing_ffmpeg else "secondary")
        gallery_online_button.set_kind("primary" if missing_gallery and not missing_ffmpeg else "secondary")
        refresh_button.set_kind("primary" if not missing_ffmpeg and not missing_gallery else "secondary")

    def set_busy(busy: bool) -> None:
        footer_var.set("工具操作进行中…" if busy else "本地工具与版本")
        buttons = (
            update_button,
            reset_button,
            refresh_button,
            ffmpeg_check_button,
            ffmpeg_online_button,
            ffmpeg_seed_button,
            ffmpeg_reset_button,
            gallery_check_button,
            gallery_online_button,
            gallery_remove_button,
        )
        if busy:
            for button in buttons:
                button.state(["disabled"])
        else:
            update_button.state(["!disabled"])
            refresh_button.state(["!disabled"])
            refresh(force=True)

    def finish_action(result, action_label: str) -> None:
        if not _window_exists(dialog):
            return
        invalidate_tool_inventory(engine_module)
        set_busy(False)
        operation_var.set(result.message)

        if result.action == "check" and result.tool in {"ffmpeg", "gallery-dl"}:
            if result.tool == "ffmpeg":
                ffmpeg_update_var.set(result.message)
            else:
                gallery_update_var.set(result.message)
            details = (
                f"当前来源：{_source_label(result.source)}\n"
                f"当前版本：{_version_label(result.version)}\n\n"
                f"在线版本：{_version_label(result.available_version)}\n"
                f"在线发布：{_version_label(result.available_release_tag)}\n\n"
                f"{result.message}"
            )
            if result.ok:
                messagebox.showinfo(engine_module.APP_NAME, details, parent=dialog)
            else:
                messagebox.showwarning(engine_module.APP_NAME, details, parent=dialog)
            return

        if result.tool == "ffmpeg" and result.changed:
            ffmpeg_update_var.set("本地 FFmpeg 状态已变化；可再次点击“检查 FFmpeg 更新”确认在线发布身份。")
        if result.tool == "gallery-dl" and result.changed:
            gallery_update_var.set("本地 gallery-dl 状态已变化；可再次点击“检查 gallery-dl 更新”确认可信 PyPI 发布身份。")
        if result.ok:
            messagebox.showinfo(
                engine_module.APP_NAME,
                f"{action_label}完成。\n\n当前来源：{_source_label(result.source)}\n版本：{_version_label(result.version)}\n\n{result.message}",
                parent=dialog,
            )
        else:
            messagebox.showwarning(
                engine_module.APP_NAME,
                f"{action_label}未完成。\n\n{result.message}",
                parent=dialog,
            )

    def run_managed_action(
        tool: str,
        action: str,
        action_label: str,
        status_text: str,
        *,
        channel: str | None = None,
    ) -> None:
        operation_var.set(status_text)
        if action == "check" and tool == "ffmpeg":
            ffmpeg_update_var.set("正在检查更新…")
        if action == "check" and tool == "gallery-dl":
            gallery_update_var.set("正在检查更新…")
        set_busy(True)

        request = ManagedToolActionRequest(
            tool=tool,
            action=action,
            user_initiated=True,
            channel=channel,
        )

        def worker() -> None:
            result = perform_managed_tool_action(engine_module, request)
            try:
                dialog.after(0, finish_action, result, action_label)
            except tk.TclError:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def check_ffmpeg() -> None:
        run_managed_action(
            "ffmpeg",
            "check",
            "检查 FFmpeg 更新",
            "正在检查可信 FFmpeg provider 的发布元数据…",
        )

    def update_ytdlp() -> None:
        run_managed_action(
            "yt-dlp",
            "update",
            "yt-dlp 更新",
            "正在创建/更新托管 yt-dlp…",
            channel="stable",
        )

    def reset_ytdlp() -> None:
        if not messagebox.askyesno(
            engine_module.APP_NAME,
            "删除用户目录中的托管 yt-dlp，并恢复使用发行包随附版本？\n\n不会删除任何下载文件或设置。",
            parent=dialog,
        ):
            return
        run_managed_action(
            "yt-dlp",
            "reset",
            "恢复随包 yt-dlp",
            "正在恢复随包 yt-dlp…",
        )

    def install_ffmpeg_online() -> None:
        if not messagebox.askyesno(
            engine_module.APP_NAME,
            "从可信 BtbN FFmpeg 构建源下载并安装/更新托管 FFmpeg？\n\n"
            "Galaxy 会先校验来源、SHA-256、归档布局、解压资源上限以及 ffmpeg/ffprobe 可执行性，并把发布身份写入 staging。"
            "全部通过后才替换 runtime/tools 中的托管版本。\n发行包内 FFmpeg 不会被修改。",
            parent=dialog,
        ):
            return
        action = "update" if existing_managed_ffmpeg(engine_module) is not None else "install"
        run_managed_action(
            "ffmpeg",
            action,
            "在线安装 / 更新 FFmpeg",
            "正在解析可信 FFmpeg 构建、下载并验证…",
        )

    def seed_ffmpeg() -> None:
        run_managed_action(
            "ffmpeg",
            "seed",
            "从随包创建托管 FFmpeg",
            "正在从已验证的随包 FFmpeg 创建托管副本并校验…",
        )

    def reset_ffmpeg() -> None:
        if not messagebox.askyesno(
            engine_module.APP_NAME,
            "删除 runtime/tools 中的托管 FFmpeg，并恢复使用发行包随附版本？\n\n不会删除媒体文件或设置。",
            parent=dialog,
        ):
            return
        run_managed_action(
            "ffmpeg",
            "reset",
            "恢复随包 FFmpeg",
            "正在恢复随包 FFmpeg…",
        )

    def check_gallery_dl() -> None:
        run_managed_action(
            "gallery-dl",
            "check",
            "检查 gallery-dl 更新",
            "正在读取可信 PyPI gallery-dl 发布元数据…",
        )

    def install_or_update_gallery_dl() -> None:
        inventory = tool_inventory(engine_module, refresh=True)
        action = _gallery_action_from_inventory(inventory)
        label = _gallery_action_label(inventory)
        if not messagebox.askyesno(
            engine_module.APP_NAME,
            f"{label}？\n\nGalaxy 只从固定 PyPI gallery-dl 项目元数据解析稳定版通用 wheel，并在替换前校验 SHA-256、包元数据、解压预算和 provenance。",
            parent=dialog,
        ):
            return
        run_managed_action(
            "gallery-dl",
            action,
            label,
            "正在解析可信 PyPI 发布、下载并验证 gallery-dl…",
        )

    def remove_gallery_dl() -> None:
        if not messagebox.askyesno(
            engine_module.APP_NAME,
            "移除托管 gallery-dl？\n\n只会删除 runtime/tools 中的 gallery-dl 托管副本，不会删除任何已下载文件、历史记录或设置。",
            parent=dialog,
        ):
            return
        run_managed_action(
            "gallery-dl",
            "remove",
            "移除 gallery-dl",
            "正在移除托管 gallery-dl…",
        )

    # Wrap long explanations to the actual viewport rather than the old
    # fixed 780px width (which clipped at narrow windows).
    def resize_intro(event):
        width = max(1, event.width - 4)
        if int(intro.cget("wraplength")) != width:
            intro.configure(wraplength=width)

    def resize_card(event):
        width = max(1, event.width - 38)
        for label in card.winfo_children():
            if isinstance(label, tk.Label) and int(label.cget("wraplength") or 0) > 0:
                if int(label.cget("wraplength")) != width:
                    label.configure(wraplength=width)

    content.bind("<Configure>", resize_intro, add="+")
    card.bind("<Configure>", resize_card, add="+")

    def close() -> None:
        window._tools_window = None
        dialog.destroy()

    dialog.protocol("WM_DELETE_WINDOW", close)
    refresh(force=True)


def install_desktop_tools(engine_module):
    window_cls = engine_module.EngineWindow
    if getattr(window_cls, "_galaxy_desktop_tools_installed", False):
        return window_cls

    register_desktop_presenter(
        window_cls,
        "tools",
        "desktop-tools",
        lambda window: _show_tools(window, engine_module),
        order=135,
    )

    def after_build_ui(window) -> None:
        actions = window._copy_diag_button.master
        window._tools_button = ui.ActionButton(
            actions,
            text="工具",
            command=lambda: show_desktop_presenter(window, "tools"),
            kind="ghost",
            compact=True,
        )
        window._tools_button.pack(side="left", padx=(8, 0))

    register_after_build_ui_hook(window_cls, "desktop-tools", after_build_ui, order=135)
    window_cls._galaxy_desktop_tools_installed = True
    return window_cls
