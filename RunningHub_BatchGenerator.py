#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RunningHub 全能图片2.0 批量生图 —— 监听模式 (V2.3 模块化)
======================================================
运行方式：  python RunningHub_BatchGenerator.py
"""

import ctypes
import os
import signal
import sys
import threading
import time
from dataclasses import replace

from rich.live import Live

from src.api.runninghub import RunningHubClient

# 导入自定义模块
from src.core.config import CONFIG_PATH, ROOT_DIR, STATE_PATH, AppConfig
from src.core.logger import _PanelHandler, logger, setup_logger
from src.core.state import StateManager
from src.processor.batch import BatchProcessor
from src.ui.dashboard import DashboardUI
from src.ui.wizard import SetupWizard

# ─────────────────────── 辅助函数 ───────────────────────


def set_console_title(title: str) -> None:
    """运行期间修改 CMD 窗口标题 (跨平台)"""
    if os.name == "nt":
        try:
            ctypes.windll.kernel32.SetConsoleTitleW(title)
        except Exception:
            pass
    else:
        try:
            sys.stdout.write(f"\033]0;{title}\007")
            sys.stdout.flush()
        except Exception:
            pass


def _find_sample_white_filenames(watch_dir: str, cfg: AppConfig) -> list:
    """在第一个产品文件夹中找白底图例，用于向导。"""
    try:
        products = BatchProcessor.list_all_products(watch_dir, cfg)
        if products:
            files = BatchProcessor.get_image_files(products[0])
            if files:
                return [os.path.basename(f) for f in files]
    except Exception:
        pass
    return []


# ─────────────────────── 信号处理 ───────────────────────

_stop_event = threading.Event()


def _handle_sigint(sig, frame) -> None:
    if not _stop_event.is_set():
        _stop_event.set()
        logger.warning("收到 Ctrl+C，当前批次处理完后退出（再按一次强制退出）。")
    else:
        logger.warning("强制退出。")
        sys.exit(0)


# ─────────────────────── 主程序 ───────────────────────


def main() -> None:
    set_console_title("RunningHub 批量自动化生图工具 v2.3 (模块化)")

    # 1. 加载基础配置
    cfg = AppConfig.from_file(CONFIG_PATH)

    # 2. 初始化环境 (日志、状态、信号)
    console_handler, _ = setup_logger(cfg.log_level, cfg.log_file)
    signal.signal(signal.SIGINT, _handle_sigint)
    state = StateManager(STATE_PATH)
    ui = DashboardUI(cfg)
    wizard = SetupWizard(cfg, ui)

    # 3. 启动向导
    watch_dir = wizard.ask_watch_dir()
    scene_dir = os.path.join(watch_dir, cfg.scene_dir_name)
    output_root = os.path.join(watch_dir, cfg.output_dir_name)
    os.makedirs(output_root, exist_ok=True)
    cfg = replace(cfg, watch_dir=watch_dir, scene_dir=scene_dir, output_root=output_root)

    # --- AI 对齐向导与立即执行 ---
    do_align = wizard.ask_if_align()
    cfg = replace(cfg, do_align=do_align)
    if cfg.do_align:
        template_dir = wizard.ask_template_dir()
        cfg = replace(cfg, template_dir=template_dir)
        if cfg.template_dir:
            ui._console.print("\n[bold cyan]🚀 正在启动 AI 视觉对齐引擎...[/]")

            # --- 动态导入 AI 核心库以提升冷启动速度 ---
            import torch

            from src.processor.vision_processor import VisionProcessor
            # --------------------------------------

            v_processor = VisionProcessor(model_dir=ROOT_DIR, ui_delegate=ui)
            # 显式排除场景图和输出目录，不进行 AI 分类
            v_processor.run_image_sorting(
                cfg.template_dir,
                cfg.watch_dir,
                exclude_names=[cfg.scene_dir_name, cfg.output_dir_name],
            )

            # 清理显存碎片
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

            ui._console.print("\n[bold green]✅ AI 对齐预处理已结束，素材已按照参考图就绪！[/]")
            input("\n   请按 [回车键] 继续后续配置...")
        else:
            cfg = replace(cfg, do_align=False)
    # --------------------------

    cfg = replace(cfg, api_key=wizard.ask_api_key(default=cfg.api_key))
    client = RunningHubClient(cfg)
    balance = client.query_balance()
    if balance:
        ui.state.balance_display = balance
        ui._console.print(f"[bold green]验证成功! 余额: {balance}[/]")
    else:
        ui._console.print("[bold red]无法获取余额，请检查 API KEY。[/]")

    # 获取场景图数量用于计算建议并发
    scene_images = BatchProcessor.get_image_files(cfg.scene_dir)
    scene_count = len(scene_images)

    time.sleep(1)
    generate_count = wizard.ask_generate_count(cfg.generate_count)
    cfg = replace(cfg, generate_count=generate_count)

    # 动态推荐值: 场景数 * 抽卡次数 (即单产品下总任务数)
    suggested = scene_count * cfg.generate_count
    if suggested <= 0:
        suggested = cfg.max_concurrent

    max_concurrent = wizard.ask_max_concurrent(suggested, scene_count, cfg.generate_count)
    prompt_text = wizard.ask_prompt_text(cfg.prompt_text)
    cfg = replace(cfg, max_concurrent=max_concurrent, prompt_text=prompt_text)

    # 4. 节点发现与映射
    node_map = client.resolve_node_mapping()
    if node_map is None:
        logger.error("节点映射解析失败，程序终止。")
        sys.exit(1)
    cfg = replace(cfg, node_map=node_map)

    sample_whites = _find_sample_white_filenames(watch_dir, cfg)
    scene_images = BatchProcessor.get_image_files(cfg.scene_dir)
    if scene_images and sample_whites:
        scene_mapping = wizard.ask_scene_mapping(
            scene_images, sample_whites, len(node_map["white_bg"])
        )
        # 锁定预期素材数量作为校验基准
        cfg = replace(cfg, scene_mapping=scene_mapping, expected_white_count=len(sample_whites))

    # 5. 准备仪表盘
    s = ui.state
    s.watch_dir = watch_dir
    s.scene_count = len(scene_images)
    s.white_slot_count = len(node_map["white_bg"])
    s.generate_count = cfg.generate_count
    s.max_concurrent = cfg.max_concurrent
    s.prompt_display = (
        cfg.prompt_text[:20] + "..." if len(cfg.prompt_text) > 20 else cfg.prompt_text
    )
    s.scene_mapping = cfg.scene_mapping
    ui._clear()
    ui._show_header("配置确认 ✓ 即将启动")
    time.sleep(1)

    # 6. 切换日志到仪表盘 Panel
    panel_handler = _PanelHandler(ui.log_buffer, ui.refresh)
    panel_handler.setLevel(logger.level)
    logger.removeHandler(console_handler)
    logger.addHandler(panel_handler)

    # 7. 运行主处理引擎
    stop_event = threading.Event()
    with Live(ui.build(), console=ui._console, screen=True, refresh_per_second=2) as live:
        ui.state.live = live
        ui.start_kb_listener(stop_event, client)
        ui.preload_history(state.get_history())

        processor = BatchProcessor(cfg, client, state, ui)

        # 信号中转线程
        def _watch_interrupted():
            while not stop_event.is_set():
                if _stop_event.is_set():
                    processor.stop()
                    stop_event.set()
                time.sleep(0.5)

        threading.Thread(target=_watch_interrupted, daemon=True).start()

        try:
            # B. 执行主处理逻辑
            processor.run(node_map)
        except Exception as e:
            logger.exception("主循环异常: %s", e)

    logger.removeHandler(panel_handler)
    logger.addHandler(console_handler)
    logger.info("[退出] 脚本已停止。")


if __name__ == "__main__":
    main()
