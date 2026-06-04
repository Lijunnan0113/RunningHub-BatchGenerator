import datetime
import logging
import os
import threading
import time
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from rich import box
from rich.console import Console, Group
from rich.panel import Panel
from rich.progress_bar import ProgressBar
from rich.table import Table
from rich.text import Text

from src.core.config import AppConfig
from src.ui.platform import getch, kbhit

logger = logging.getLogger("runninghub")


@dataclass
class DashboardState:
    """仪表盘所有动态数据，集中管理。"""

    api_key_display: str = ""
    balance_display: str = ""
    watch_dir: str = ""
    scene_count: int = 0
    generate_count: int = 0
    max_concurrent: int = 0
    white_slot_count: int = 0
    white_node_ids_display: str = ""
    prompt_display: str = ""
    current_product: str = ""
    product_index: int = 0
    product_total: int = 0
    tasks_completed: int = 0
    tasks_total: int = 0
    phase: str = "等待中"
    pending_recovery_count: int = 0
    pending_recovery_tasks: list = field(default_factory=list)
    folder_details: str = ""
    scene_mapping: dict = field(default_factory=dict)
    active_slots: list = field(default_factory=list)
    log_scroll_offset: int = 0
    live: Any = None


class DashboardUI:
    """
    Rich 仪表盘 + 实时渲染 + 键盘交互。
    向导交互已拆分至 src/ui/wizard.py (SetupWizard)。
    """

    _STATUS_MAP: dict[str, tuple[str, str]] = {
        "success": ("[bold green]✔[/]", "white"),
        "partial": ("[bold yellow]▲[/]", "white"),
        "failed": ("[bold red]✘[/]", "dim"),
    }
    _STATUS_ICONS: dict[str, str] = {
        "轮询中": "[bold cyan]●[/]",
        "排队中": "[dim]◌[/]",
        "上传中": "[bold yellow]▲[/]",
        "完成": "[bold green]✔[/]",
        "失败": "[bold red]✘[/]",
        "超时": "[bold yellow]⏱[/]",
        "跳过": "[dim]○[/]",
    }
    _LEVEL_STYLES: dict[str, str] = {
        "DEBUG": "dim",
        "INFO": "cyan",
        "WARNING": "yellow",
        "ERROR": "bold red",
        "CRITICAL": "bold magenta",
    }
    _LOG_BUFFER_SIZE = 500

    def __init__(self, cfg: AppConfig) -> None:
        self._cfg = cfg
        self._console = Console()
        self.state = DashboardState()
        self.log_buffer: deque[str] = deque(maxlen=self._LOG_BUFFER_SIZE)
        self._completed_buf: deque[str] = deque(maxlen=10)
        self._balance_lock = threading.Lock()
        self._last_balance_update = 0.0
        self._slot_lock = threading.Lock()

        # 预填充默认值
        self.state.generate_count = cfg.generate_count
        self.state.max_concurrent = cfg.max_concurrent
        pt = cfg.prompt_text
        self.state.prompt_display = pt[:20] + "..." if len(pt) > 20 else pt
        self.state.scene_mapping = cfg.scene_mapping
        if cfg.api_key:
            self.state.api_key_display = (
                cfg.api_key[:6] + "..." + cfg.api_key[-4:] if len(cfg.api_key) > 10 else cfg.api_key
            )

    # ── 线程安全的 slot 管理 (H1) ──

    @contextmanager
    def slot_manager(self):
        """获取 slot 锁的安全上下文管理器，供 batch.py 使用。"""
        self._slot_lock.acquire()
        try:
            yield self.state.active_slots
        finally:
            self._slot_lock.release()

    def _update_slot_locked(
        self, label: str, status: str, elapsed: int = 0, task_id: str | None = None
    ) -> None:
        """在持有 _slot_lock 的情况下更新 slot。"""
        for slot in self.state.active_slots:
            if slot["label"] == label:
                slot["status"] = status
                if task_id:
                    slot["task_id"] = task_id
                slot["elapsed"] = elapsed
                return
        self.state.active_slots.append(
            {"label": label, "status": status, "elapsed": elapsed, "task_id": task_id}
        )

    def _remove_slot_locked(self, label: str) -> None:
        """在持有 _slot_lock 的情况下移除 slot。"""
        self.state.active_slots = [s for s in self.state.active_slots if s["label"] != label]

    # ── 渲染 ──

    def refresh(self) -> None:
        if self.state.live is not None:
            try:
                self.state.live.update(self.build())
            except Exception:
                pass

    def build(self) -> Panel:
        s = self.state
        config_panel = self._draw_config_panel(s)

        # 任务 + 映射 (左右分栏)
        middle_row = Table.grid(expand=True)
        middle_row.add_column(ratio=1)
        middle_row.add_column(ratio=1)
        middle_row.add_row(self._draw_task_panel(s), self._draw_mapping_panel(s))

        activity = self._draw_activity(s)
        logs = self._draw_logs(s)

        return Panel(
            Group(config_panel, middle_row, activity, logs),
            title="[bold cyan] 🏃 RunningHub 批量生图自动化 v2.3 [/]",
            title_align="center",
            subtitle="[dim] ↑/↓ 滚动日志 | End 回底部 | [R] 刷新余额 | Ctrl+C 退出 [/]",
            box=box.ROUNDED,
            expand=True,
            padding=(0, 1),
            border_style="cyan",
        )

    def _draw_task_panel(self, s: DashboardState) -> Panel:
        total = max(s.tasks_total, 1)
        done = s.tasks_completed
        pct = (done / total) if s.tasks_total > 0 else 0

        product_progress = (
            f" [dim](第 {s.product_index} / {s.product_total} 个文件夹)[/]"
            if s.product_total > 0
            else ""
        )
        folder_text = Text.from_markup(
            f" 📂 [bold white]当前文件夹:[/] {s.current_product or '正在准备...'}{product_progress}"
        )

        is_current_done = s.tasks_total > 0 and s.tasks_completed >= s.tasks_total
        if not s.current_product and s.product_index > 0 and s.product_index == s.product_total:
            is_current_done = True

        done_folders = s.product_index if is_current_done else max(0, s.product_index - 1)

        overall_pct = (done_folders / s.product_total) if s.product_total > 0 else 0
        overall_bar = ProgressBar(
            total=max(s.product_total, 1),
            completed=done_folders,
            width=30,
            style="dim",
            complete_style="green",
        )

        details = s.folder_details.replace("x白底", " 张白底图").replace("x场景", " 张场景图")
        if len(details) > 30:
            details = details[:27] + "..."
        material_text = Text.from_markup(
            f" 📦 [bold yellow]包含素材:[/] {details or '正在扫描...'}"
        )

        status_text = Text.from_markup(f" ⚡ [bold cyan]状态步骤:[/] {s.phase}")

        if s.tasks_total > 0:
            stats_line = Text.from_markup(f" ✅ [bold green]已完成: {done} / {s.tasks_total}[/]")
        else:
            stats_line = Text.from_markup(" ✅ [bold green]进度:[/] [dim]等待...[/]")

        bar = ProgressBar(total=total, completed=done, width=30, style="dim", complete_style="cyan")

        content = Table.grid(expand=True)
        content.add_column(ratio=1)
        content.add_row(folder_text)
        content.add_row(material_text)
        content.add_row(status_text)
        content.add_row(Text(""))
        content.add_row(
            Group(
                Text.from_markup(
                    f" [bold green]{overall_pct:.1%}[/]"
                    f" [dim]目录进度 ({done_folders}/{s.product_total} 已完成)[/]"
                ),
                overall_bar,
            )
        )
        content.add_row(
            Group(
                Text.from_markup(
                    f" [bold cyan]{pct:.1%}[/] [dim]产品进度 ({done}/{s.tasks_total} 任务)[/]"
                ),
                bar,
            )
        )
        content.add_row(Text(""))
        content.add_row(stats_line)

        return Panel(
            content,
            border_style="cyan",
            box=box.ROUNDED,
            title="[bold] 📊 任务进度 [/]",
            height=11,
        )

    def _draw_mapping_panel(self, s: DashboardState) -> Panel:
        grid = Table.grid(expand=True)
        grid.add_column(ratio=2, style="cyan")
        grid.add_column(ratio=1, style="dim")
        grid.add_column(ratio=5, style="green")

        mapping = s.scene_mapping or {}
        display_items = sorted(mapping.items())[:7]

        for scene_idx, whites in display_items:
            grid.add_row(f"  场景 {scene_idx:02d}", " → ", f"素材 {whites}")

        if not mapping:
            grid.add_row("  [dim]暂无映射配置[/]", "", "")
        elif len(mapping) > 7:
            grid.add_row(f"  [dim]... 及其余 {len(mapping) - 7} 个场景[/]", "", "")

        return Panel(
            grid,
            border_style="cyan",
            box=box.ROUNDED,
            title="[bold] 🗺️ 场景图对应关系 [/]",
            height=11,
        )

    def _draw_config_panel(self, s: DashboardState) -> Panel:
        grid = Table.grid(expand=True)
        for _ in range(4):
            grid.add_column(ratio=1)

        bal_str = s.balance_display or "查询中..."
        if "[" in bal_str and "]" in bal_str:
            bal_text = Text.from_markup(f" [dim]余额:[/] {bal_str}")
        else:
            bal_text = Text.from_markup(f" [dim]余额:[/] [bold green]{bal_str}[/]")

        grid.add_row(
            Text.from_markup(f" [dim]KEY:[/] {s.api_key_display}"),
            bal_text,
            Text.from_markup(f" [dim]并发:[/] {s.max_concurrent} 线程"),
            Text.from_markup(f" [dim]抽卡:[/] {s.generate_count} 张/组"),
        )
        grid.add_row(
            Text.from_markup(f" [dim]监听:[/] [cyan]{os.path.basename(s.watch_dir) or '未选'}[/]"),
            Text.from_markup(f" [dim]提示词:[/] {s.prompt_display}"),
            Text.from_markup(f" [dim]素材位:[/] {s.white_slot_count}"),
            Text.from_markup(f" [dim]场景数:[/] {s.scene_count}"),
        )
        return Panel(grid, border_style="cyan", box=box.ROUNDED, title="[bold] ⚙️ 运行配置 [/]")

    def _draw_activity(self, s: DashboardState) -> Table:
        grid = Table.grid(expand=True)
        for _ in range(3):
            grid.add_column(ratio=1)

        # 1. 正在生图
        active_list = Text()
        for slot in s.active_slots[:5]:
            icon = self._STATUS_ICONS.get(slot.get("status", ""), "◌")
            label = slot.get("label", "?")
            tid = slot.get("task_id")
            suffix = f" [dim](#{str(tid)[-4:]})[/]" if tid else ""
            active_list.append_text(Text.from_markup(f" {icon} {label}{suffix}\n"))
        if not s.active_slots:
            active_list.append("\n  [dim]等待任务...[/]")

        # 2. 异常/补漏
        error_list = Text()
        rc = s.pending_recovery_count
        if rc > 0:
            error_list.append_text(Text.from_markup(f" ⚠️ [bold yellow]{rc}[/] 个任务待补漏\n"))
            for info in s.pending_recovery_tasks[:4]:
                error_list.append_text(Text.from_markup(f" {info}\n"))
            error_list.append_text(Text.from_markup(" [dim]后台自动轮询结果中...[/]"))
        else:
            error_list.append("\n  [dim]暂无异常卡顿[/]")

        # 3. 成功历史
        done_list = Text()
        for entry in list(self._completed_buf)[-5:][::-1]:
            done_list.append_text(Text.from_markup(f" {entry}\n"))
        if not self._completed_buf:
            done_list.append("\n  [dim]无历史纪录[/]")

        grid.add_row(
            Panel(
                active_list,
                title="[bold cyan]正在生图[/]",
                height=7,
                border_style="dim",
            ),
            Panel(
                error_list,
                title="[bold yellow]异常/补漏[/]",
                height=7,
                border_style="yellow" if rc > 0 else "dim",
            ),
            Panel(done_list, title="[bold green]成功历史[/]", height=7, border_style="dim"),
        )
        return grid

    def _draw_logs(self, s: DashboardState) -> Text:
        log_renderable = Text()
        all_logs = list(self.log_buffer)
        total = len(all_logs)
        display = 10

        scroll_hint = f" [yellow](偏移 {s.log_scroll_offset})[/]" if s.log_scroll_offset > 0 else ""
        log_renderable.append_text(Text.from_markup(f"  [dim]实时日志{scroll_hint} :[/]\n"))

        view = (
            all_logs[
                max(0, total - display - s.log_scroll_offset) : max(0, total - s.log_scroll_offset)
            ]
            if total > 0
            else ["  等待数据..."]
        )
        for line in view:
            colored = False
            for lvl, style in self._LEVEL_STYLES.items():
                tag = f"[{lvl}]"
                if tag in line:
                    idx = line.find(tag)
                    log_renderable.append(f"  {line[:idx]}", style="dim")
                    log_renderable.append(tag, style=style)
                    log_renderable.append(f"{line[idx + len(tag) :]}\n", style="white")
                    colored = True
                    break
            if not colored:
                if "[" in line and "]" in line:
                    log_renderable.append_text(Text.from_markup(f"  {line}\n"))
                else:
                    log_renderable.append(f"  {line}\n", style="dim")
        return log_renderable

    # ── Slot 管理（兼容旧接口 + 新增线程安全接口） ──

    def update_slot(
        self, label: str, status: str, elapsed: int = 0, task_id: str | None = None
    ) -> None:
        """更新或添加 slot。"""
        with self._slot_lock:
            self._update_slot_locked(label, status, elapsed, task_id)
        self.refresh()

    def update_vision_state(self, status: str, count: int, total: int, current_item: str) -> None:
        """视觉预处理阶段的状态同步"""
        self.state.phase = status
        self.state.product_index = count
        self.state.product_total = total
        self.state.current_product = current_item
        self.refresh()

    def remove_slot(self, label: str) -> None:
        """移除 slot。"""
        with self._slot_lock:
            self._remove_slot_locked(label)
        self.refresh()

    _TRANSIENT_STATUSES = (
        "[bold red]刷新失败[/]",
        "[bold red]异常[/]",
        "[dim]正在刷新...[/]",
        "[yellow]刷新频繁(10s内)[/]",
    )

    def _revert_balance(self, old_bal: str) -> None:
        """定时器回调：恢复余额显示（如果当前还是错误状态或正在刷新）。"""
        if self.state.balance_display in self._TRANSIENT_STATUSES:
            self.state.balance_display = old_bal
            self.refresh()

    def trigger_balance_refresh(self, client: Any) -> None:
        """从服务器异步查余额并更新 UI，带 10s 冷却和防抖。"""
        if self.state.balance_display not in self._TRANSIENT_STATUSES:
            self._last_normal_balance = self.state.balance_display

        old_bal = getattr(self, "_last_normal_balance", self.state.balance_display)
        now = time.time()

        if now - self._last_balance_update < 10:
            self.state.balance_display = "[yellow]刷新频繁(10s内)[/]"
            self.refresh()
            threading.Timer(1.5, self._revert_balance, args=(old_bal,)).start()
            return

        if not self._balance_lock.acquire(blocking=False):
            return

        self.state.balance_display = "[dim]正在刷新...[/]"
        self.refresh()

        def _task():
            try:
                new_bal = client.query_balance()
                if new_bal:
                    self.state.balance_display = new_bal
                    self._last_balance_update = time.time()
                else:
                    self.state.balance_display = "[bold red]刷新失败[/]"
                    threading.Timer(3.0, self._revert_balance, args=(old_bal,)).start()
            except Exception:
                self.state.balance_display = "[bold red]异常[/]"
                threading.Timer(3.0, self._revert_balance, args=(old_bal,)).start()
            finally:
                self._balance_lock.release()
                self.refresh()

        threading.Thread(target=_task, daemon=True).start()

    def add_to_completed(self, name: str, status: str) -> None:
        new_buf = deque(maxlen=self._completed_buf.maxlen)
        pattern = f"]{name}[/]"
        for item in self._completed_buf:
            if pattern not in item:
                new_buf.append(item)
        self._completed_buf = new_buf

        ts = datetime.datetime.now().strftime("%m-%d %H:%M:%S")
        icon, style = self._STATUS_MAP.get(status, ("[dim]○[/]", "dim"))
        self._completed_buf.append(f"{icon} [{style}]{name}[/] [dim]({ts})[/]")
        self.refresh()

    def preload_history(self, history: dict) -> None:
        items = [
            (n, info["status"], info.get("time", ""))
            for n, info in history.items()
            if info.get("status") in ("success", "partial", "failed")
        ]
        items.sort(key=lambda x: x[2])
        for name, status, t_str in items[-10:]:
            ts = t_str[5:] if len(t_str) >= 19 else t_str
            icon, style = self._STATUS_MAP.get(status, ("[dim]○[/]", "dim"))
            self._completed_buf.append(f"{icon} [{style}]{name}[/] [dim]({ts})[/]")

    # ── 键盘监听 ──

    def start_kb_listener(self, stop_event: threading.Event, client: Any) -> None:
        def _listener() -> None:
            while not stop_event.is_set():
                try:
                    if kbhit():
                        ch = getch()
                        if ch in (b"r", b"R"):
                            self.log_buffer.append(" [bold cyan]▶[/] 正在尝试手动刷新余额...")
                            self.trigger_balance_refresh(client)

                        if ch in (b"\x00", b"\xe0"):
                            ch = getch()
                            max_s = max(0, len(self.log_buffer) - 8)
                            if ch == b"H":  # Up
                                self.state.log_scroll_offset = min(
                                    max_s, self.state.log_scroll_offset + 1
                                )
                            elif ch == b"P":  # Down
                                self.state.log_scroll_offset = max(
                                    0, self.state.log_scroll_offset - 1
                                )
                            elif ch == b"I":  # PageUp
                                self.state.log_scroll_offset = min(
                                    max_s, self.state.log_scroll_offset + 5
                                )
                            elif ch == b"Q":  # PageDown
                                self.state.log_scroll_offset = max(
                                    0, self.state.log_scroll_offset - 5
                                )
                            elif ch == b"G":  # Home
                                self.state.log_scroll_offset = max_s
                            elif ch == b"O":  # End
                                self.state.log_scroll_offset = 0
                        # Unix: 处理 ANSI 转义序列 (方向键 = ESC [ A/B/C/D)
                        elif ch == b"\x1b":
                            if kbhit():
                                ch2 = getch()
                                if ch2 == b"[" and kbhit():
                                    ch3 = getch()
                                    max_s = max(0, len(self.log_buffer) - 8)
                                    if ch3 == b"A":  # Up
                                        self.state.log_scroll_offset = min(
                                            max_s, self.state.log_scroll_offset + 1
                                        )
                                    elif ch3 == b"B":  # Down
                                        self.state.log_scroll_offset = max(
                                            0, self.state.log_scroll_offset - 1
                                        )
                                    elif ch3 == b"5":  # PageUp (ESC [ 5 ~)
                                        getch()  # consume ~
                                        self.state.log_scroll_offset = min(
                                            max_s, self.state.log_scroll_offset + 5
                                        )
                                    elif ch3 == b"6":  # PageDown (ESC [ 6 ~)
                                        getch()  # consume ~
                                        self.state.log_scroll_offset = max(
                                            0, self.state.log_scroll_offset - 5
                                        )
                                    elif ch3 == b"H":  # Home
                                        self.state.log_scroll_offset = max_s
                                    elif ch3 == b"F":  # End
                                        self.state.log_scroll_offset = 0
                        self.refresh()
                except Exception:
                    pass
                time.sleep(0.05)

        threading.Thread(target=_listener, daemon=True).start()

    # ── 屏幕控制 ──

    def _clear(self) -> None:
        os.system("cls" if os.name == "nt" else "clear")

    def _show_header(self, title: str, extra: Any = None) -> None:
        s = self.state
        cfg_text = Text()
        cfg_text.append("  [目录] ", style="dim")
        cfg_text.append(f"{s.watch_dir or '未选择'}\n")
        cfg_text.append("  [认证] ", style="dim")
        if s.api_key_display:
            cfg_text.append(s.api_key_display)
            if s.balance_display:
                cfg_text.append("  余额: ", style="dim")
                cfg_text.append(s.balance_display, style="green")
        else:
            cfg_text.append("等待输入...", style="dim italic")
        cfg_text.append("\n")
        cfg_text.append("  [配置] ", style="dim")
        cfg_text.append(f"抽卡 {s.generate_count} 次/组")
        if s.max_concurrent:
            cfg_text.append(f"  并发 {s.max_concurrent}")
        cfg_text.append("\n")
        if s.prompt_display:
            cfg_text.append("  [词条] ", style="dim")
            cfg_text.append(s.prompt_display)
        inner: Any = cfg_text if extra is None else Group(cfg_text, Text(""), extra)
        self._console.print(
            Panel(
                inner,
                title=f"[bold white]RunningHub 启动向导[/]  [cyan]{title}[/]",
                border_style="cyan",
                box=box.ROUNDED,
                padding=(0, 2),
            )
        )
        self._console.print("")
