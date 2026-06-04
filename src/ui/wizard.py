#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SetupWizard — 向导式交互配置模块。
从 DashboardUI 中提取的所有 ask_* 方法和场景映射交互。
"""

import datetime
import os
import sys
import time
from typing import Any

from src.ui.platform import getch

try:
    import tkinter as tk
    from tkinter import filedialog

    HAS_TK = True
except ImportError:
    HAS_TK = False

from rich import box
from rich.console import Group
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from src.core.config import AppConfig


class SetupWizard:
    """
    启动向导：目录选择、API Key、参数配置、场景映射。
    依赖 DashboardUI 的 _console 和 _show_header 进行界面渲染。
    """

    def __init__(self, cfg: AppConfig, ui: Any) -> None:
        self._cfg = cfg
        self._ui = ui

    # ── 内部工具 ──

    def _pick_folder(self, title: str = "选择要监听的产品父文件夹") -> str:
        if not HAS_TK:
            self._ui._console.print("[yellow]提示: 未安装 tkinter，使用命令行输入路径。[/]")
            path = input(f"  {title}: ").strip().strip('"').strip("'")
            return path.replace("\\", "/") if path else ""
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        folder = filedialog.askdirectory(title=title, parent=root)
        root.destroy()
        return folder

    def _ask_value(
        self,
        title: str,
        desc: str,
        default: Any,
        prompt: str,
        validator: Any = None,
        extra: Any = None,
    ) -> Any:
        """标准化向导输入助手。"""
        while True:
            self._ui._clear()
            self._ui._show_header(title, extra=extra)
            self._ui._console.print(f" [bold cyan]💡 说明:[/] [white]{desc}[/]")

            # 脱敏与格式化显示
            d_str = str(default)
            is_key = "认证" in title or "KEY" in title
            display_val = (
                (d_str[:6] + "..." + d_str[-4:]) if (is_key and len(d_str) > 10) else d_str
            )
            self._ui._console.print(
                f" [bold cyan]🔌 默认:[/] [bold green]{display_val or '未配置'}[/]"
            )

            self._ui._console.print(
                " [dim]提示: 请输入新值，或直接 [bold white]按回车[/]"
                " 使用上述默认值 (输入 q 退出)[/]"
            )
            self._ui._console.print("")

            try:
                ts = datetime.datetime.now().strftime("%H:%M:%S")
                raw = input(f"{ts} [询问] {prompt}: ").strip()
                if raw.lower() == "q":
                    sys.exit(0)
                if raw == "":
                    return default
                if validator:
                    val = validator(raw)
                    if val is not None:
                        return val
                    continue
                return raw
            except (EOFError, KeyboardInterrupt):
                sys.exit(0)

    # ── 向导步骤 ──

    def ask_watch_dir(self) -> str:
        self._ui._clear()
        self._ui._show_header("选择产品目录")
        self._ui._console.print("[bold yellow]说明:[/]")
        self._ui._console.print("  请选择包含所有产品文件夹的 [父文件夹]。")
        self._ui._console.print("  └── [cyan]父文件夹[/]")
        self._ui._console.print(f"      ├── [cyan]{self._cfg.scene_dir_name}[/]  (放入底图)")
        self._ui._console.print("      ├── [green]产品A[/]  (放入白底图)")
        self._ui._console.print("      └── ...")
        self._ui._console.print("")
        while True:
            path = self._pick_folder().replace("\\", "/")
            if not path:
                print("未选择任何目录，程序结束。")
                sys.exit(0)
            scene_dir = os.path.join(path, self._cfg.scene_dir_name)
            if not os.path.isdir(scene_dir):
                self._ui._console.print(
                    f"[bold red]错误:[/] 找不到 [{self._cfg.scene_dir_name}] 文件夹",
                    style="red",
                )
                self._ui._console.print("请重新选择，或按 Ctrl+C 退出。\n")
                continue
            self._ui.state.watch_dir = path
            return path

    def ask_api_key(self, default: str) -> str:
        def _val(raw: str):
            if not raw:
                self._ui._console.print("[red]错误: API KEY 不能为空！[/]")
                time.sleep(1)
                return None
            return raw

        desc = "请输入您的 RunningHub API KEY [dim](在官网上进行获取)[/]。"
        final = self._ask_value("身份认证", desc, default, "API KEY", _val)
        self._ui.state.api_key_display = (
            final[:6] + "..." + final[-4:] if len(final) > 10 else final
        )
        return final

    def ask_generate_count(self, default: int) -> int:
        def _val(raw: str):
            if raw.isdigit() and 1 <= int(raw) <= 200:
                return int(raw)
            self._ui._console.print("[red]请输入 1~200 之间的整数！[/]")
            time.sleep(1)
            return None

        desc = "设定每组白底图对应生成的张数（即每张场景图的任务数）。"
        final = self._ask_value("设定抽卡次数", desc, default, "抽卡张数", _val)
        self._ui.state.generate_count = final
        return final

    def ask_max_concurrent(self, default: int, scene_count: int = 0, gen_count: int = 0) -> int:
        desc = "本地同时处理的任务线程数（包含提交、等待、下载全过程）。"
        if scene_count > 0 and gen_count > 0:
            desc += (
                f"\n   [yellow]计算依据: {scene_count} 场景 × {gen_count} 抽卡"
                f" = {default} 总任务数 (设定为此值可实现单产品最优处理速度)[/]"
            )

        def _val(raw: str):
            if raw.isdigit() and 1 <= int(raw) <= 100:
                return int(raw)
            self._ui._console.print("[red]请输入 1~100 之间的整数！[/]")
            time.sleep(1)
            return None

        final = self._ask_value("设定并发任务数", desc, default, "并发数", _val)
        self._ui.state.max_concurrent = final
        return final

    def ask_prompt_text(self, default: str) -> str:
        display = default if len(default) <= 200 else default[:200] + "..."
        extra = Group(
            Text("  [当前提示词内容]:", style="bold cyan"),
            Panel(display, border_style="dim", padding=(0, 2)),
        )
        final = self._ask_value(
            "配置提示词 (Prompt)",
            "任务提交时使用的核心生图咒语。",
            default,
            "输入提示词",
            extra=extra,
        )
        self._ui.state.prompt_display = final[:20] + "..." if len(final) > 20 else final
        return final

    def ask_if_align(self) -> bool:
        """询问是否执行 AI 自动对齐。"""

        def _val(raw: str):
            if raw.lower() in ("y", "yes", "是"):
                return True
            if raw.lower() in ("n", "no", "否"):
                return False
            self._ui._console.print("[red]请输入 Y 或 N！[/]")
            time.sleep(1)
            return None

        desc = (
            "是否在正式生图前，通过 AI 深度学习技术自动调整各文件夹内的图片顺序？\n"
            "   [dim]开启后可确保 01.jpg/02.jpg 等角度在所有产品中高度统一。[/]"
        )
        return self._ask_value("AI 自动对齐优化", desc, "N", "开启对齐(Y/N)", _val)

    def ask_template_dir(self) -> str:
        """引导选择参考模板目录。"""
        self._ui._clear()
        self._ui._show_header("选择参考标准")
        self._ui._console.print(
            " [bold cyan]💡 说明:[/] [white]请选择一个"
            "[bold yellow]排版最完美[/bold yellow]的产品文件夹作为 AI 学习的标杆图。[/]"
        )
        self._ui._console.print("")
        while True:
            path = self._pick_folder("请选一个完美的参考产品文件夹").replace("\\", "/")
            if not path:
                self._ui._console.print("[yellow]已取消选择，默认不执行对齐。[/]")
                return ""
            return path

    def ask_scene_mapping(
        self, scene_images: list, white_filenames: list, node_slot_count: int
    ) -> dict:
        n_scenes = len(scene_images)
        n_whites = len(white_filenames)
        if n_scenes == 0 or n_whites == 0 or node_slot_count == 0:
            return {}
        selections: list[set] = [set() for _ in range(n_scenes)]
        scene_cursor = 0
        white_cursor = 0

        def _render(scene_cursor: int, white_cursor: int, msg: str = "") -> None:
            self._ui._clear()
            panel = self._build_mapping_wizard_panel(
                scene_images,
                white_filenames,
                node_slot_count,
                selections,
                scene_cursor,
                white_cursor,
                msg,
            )
            self._ui._console.print(panel)

        _render(scene_cursor, white_cursor)
        while True:
            try:
                ch = getch()
            except Exception:
                break
            msg = ""
            if ch in (b"\x00", b"\xe0"):
                try:
                    ch2 = getch()
                except Exception:
                    ch2 = b""
                if ch2 == b"H":
                    white_cursor = max(0, white_cursor - 1)
                elif ch2 == b"P":
                    white_cursor = min(n_whites - 1, white_cursor + 1)
                elif ch2 == b"M":
                    scene_cursor = (scene_cursor + 1) % n_scenes
                    white_cursor = 0
                elif ch2 == b"K":
                    scene_cursor = (scene_cursor - 1) % n_scenes
                    white_cursor = 0
                _render(scene_cursor, white_cursor)
                continue
            # Unix: ANSI 转义序列 (方向键)
            if ch == b"\x1b":
                try:
                    ch2 = getch()
                except Exception:
                    ch2 = b""
                if ch2 == b"[":
                    try:
                        ch3 = getch()
                    except Exception:
                        ch3 = b""
                    if ch3 == b"A":
                        white_cursor = max(0, white_cursor - 1)
                    elif ch3 == b"B":
                        white_cursor = min(n_whites - 1, white_cursor + 1)
                    elif ch3 == b"C":
                        scene_cursor = (scene_cursor + 1) % n_scenes
                        white_cursor = 0
                    elif ch3 == b"D":
                        scene_cursor = (scene_cursor - 1) % n_scenes
                        white_cursor = 0
                    _render(scene_cursor, white_cursor)
                    continue
            c = ch.lower()
            if c in (b" ", b"\r"):
                sel = selections[scene_cursor]
                if white_cursor in sel:
                    sel.discard(white_cursor)
                else:
                    if len(sel) >= node_slot_count:
                        msg = f"该场景已满 {node_slot_count} 个坑位！"
                    else:
                        sel.add(white_cursor)
            elif c == b"f":
                unconfigured = [i + 1 for i, s in enumerate(selections) if not s]
                if unconfigured:
                    msg = f"⚠ 场景图 {unconfigured} 尚未配置素材，请先配置！"
                    _render(scene_cursor, white_cursor, msg)
                    continue
                break
            elif c == b"a":
                sel = selections[scene_cursor]
                for i in range(min(node_slot_count, n_whites)):
                    sel.add(i)
            elif c == b"c":
                selections[scene_cursor].clear()
            elif c == b"q":
                sys.exit(0)
            _render(scene_cursor, white_cursor, msg)

        result: dict[int, list[int]] = {}
        for si, sel in enumerate(selections):
            result[si + 1] = sorted(i + 1 for i in sel)
        self._ui._clear()
        return result

    # ── 映射向导面板构建 ──

    def _build_mapping_wizard_panel(
        self,
        scene_images: list,
        white_filenames: list,
        node_slot_count: int,
        selections: list[set],
        scene_cursor: int,
        white_cursor: int,
        msg: str = "",
    ) -> Panel:
        n_scenes = len(scene_images)
        scene_path = scene_images[scene_cursor]
        scene_name = os.path.basename(scene_path)
        sel = selections[scene_cursor]
        n_sel = len(sel)
        over_limit = n_sel > node_slot_count

        scene_tabs = Text()
        scene_tabs.append("  场景图导航: ", style="dim")
        for i, _ in enumerate(scene_images):
            is_curr = i == scene_cursor
            is_done = len(selections[i]) > 0
            if is_curr:
                style = "bold cyan"
            elif is_done:
                style = "green"
            else:
                style = "dim"
            scene_tabs.append(f" 第 [ {i + 1} ] 张 ", style=style)

        middle_area = [
            Text.from_markup(
                f"\n  [bold cyan]● 当前场景:[/][bold white] {scene_name}[/]"
                f" [dim]({scene_cursor + 1}/{n_scenes})[/]"
            ),
            Text.from_markup("  [dim]↑↓ 移动 | Space 勾选 | ←/→ 切换场景[/]\n"),
        ]
        list_text = Text()
        for wi, wname in enumerate(white_filenames):
            is_cursor = wi == white_cursor
            is_checked = wi in sel
            check_str = "[bold green]✓[/]" if is_checked else " "
            cursor_str = "[bold cyan]>[/]" if is_cursor else " "
            idx_style = "bold cyan underline" if is_cursor else ("green" if is_checked else "dim")
            short_name = wname if len(wname) <= 45 else wname[:42] + "..."
            list_text.append_text(Text.from_markup(f" {cursor_str} [{check_str}] "))
            list_text.append(f"{wi + 1:2d}. {short_name}\n", style=idx_style)
        middle_area.append(list_text)

        sel_display = ",".join(str(i + 1) for i in sorted(sel)) if sel else "（未选）"
        color = "bold red" if over_limit else "bold green"
        status_line = Text.from_markup(
            f"  已选素材: [{color}]{n_sel} / {node_slot_count}[/]"
            f" [dim](工作流总坑位)[/]  索引: {sel_display}"
        )
        if msg:
            status_line.append(f"  {msg}", style="bold yellow")
        middle_area.append(status_line)
        middle_area.append(
            Text.from_markup(
                f"  [dim]注：此处的 {node_slot_count} 个坑位由您的 RunningHub 工作流节点定义"
                f"，若不足可手动增加节点。[/]"
            )
        )

        summary_area = [Rule("[bold cyan]概览[/]", style="dim")]
        row_items = []
        for i, s_sel in enumerate(selections):
            idx_str = ",".join(str(idx + 1) for idx in sorted(s_sel))
            display_val = f"[bold green][{idx_str}][/]" if idx_str else "[bold blink red][待选][/]"
            row_items.append(f"{i + 1}:{display_val}")

        summary_grid = Table.grid(padding=(0, 2))
        for i in range(0, len(row_items), 4):
            summary_grid.add_row(*row_items[i : i + 4])
        summary_area.append(summary_grid)

        return Panel(
            Group(
                Panel(scene_tabs, title="场景"),
                Group(*middle_area),
                Text(""),
                Group(*summary_area),
                Text.from_markup("\n  [bold yellow]按 'F' 正式启动[/]"),
            ),
            title="[bold white] 🏃 RunningHub 场景配置 [/]",
            border_style="cyan",
            box=box.ROUNDED,
            padding=(1, 2),
        )
