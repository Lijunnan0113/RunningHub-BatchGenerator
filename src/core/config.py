import json
import logging
import os
import sys
from dataclasses import dataclass, field

# ── 根目录计算 ──
if getattr(sys, "frozen", False):
    # 可执行文件所在的目录 (用于存放 config.json, state.json, log 等)
    ROOT_DIR = os.path.dirname(sys.executable)
    # 打包内部的临时解压目录 (用于存放内置的 icon, models 等)
    INNER_DIR = sys._MEIPASS
else:
    # 向上三级才是项目根目录 (src/core/config.py)
    ROOT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    INNER_DIR = ROOT_DIR

CONFIG_PATH = os.path.join(ROOT_DIR, "config.json")
STATE_PATH = os.path.join(ROOT_DIR, "state.json")

logger = logging.getLogger("runninghub")


@dataclass(frozen=True)
class AppConfig:
    """所有运行时配置的单一来源，替代原有散落的全局常量。"""

    # 平台
    api_key: str = ""
    webapp_id: str = ""
    base_url: str = "https://www.runninghub.cn"
    # 日志
    log_level: str = "INFO"
    log_file: str = "run.log"
    # 业务
    prompt_text: str = ""
    generate_count: int = 3
    # 目录名（相对于 watch_dir）
    scene_dir_name: str = "场景图"
    output_dir_name: str = "最终成品"
    # 算力实例类型 (lite/default/plus)
    instance_type: str = "lite"
    # 并发 & 轮询
    max_concurrent: int = 5
    max_retries: int = 3
    poll_interval: int = 10
    max_wait: int = 600
    watch_interval: int = 30
    max_folder_failures: int = 5
    expected_white_count: int = 0
    # 节点映射
    node_mapping: dict = field(default_factory=dict)
    node_discovery: dict = field(default_factory=dict)
    # 运行时（由 main/wizard 填充）
    watch_dir: str = ""
    scene_dir: str = ""
    output_root: str = ""
    node_map: dict = field(default_factory=dict)
    # 场景↔白底映射（内存，不持久化）
    scene_mapping: dict = field(default_factory=dict)
    # 视觉对齐配置
    do_align: bool = False
    template_dir: str = ""

    @classmethod
    def from_file(cls, path: str) -> "AppConfig":
        """从 config.json 加载配置，仅在 main() 调用时执行。"""
        if not os.path.isfile(path):
            logger.error("找不到配置文件: %s", path)
            sys.exit(1)
        try:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
        except json.JSONDecodeError as e:
            logger.error("config.json 解析失败: %s", e)
            sys.exit(1)

        log_cfg = raw.get("logging", {})
        conc_cfg = raw.get("concurrency", {})
        dirs_cfg = raw.get("dirs", {})

        cfg = cls(
            api_key=raw.get("api_key", ""),
            webapp_id=str(raw.get("webapp_id", "")),
            base_url=raw.get("base_url", "https://www.runninghub.cn"),
            log_level=log_cfg.get("level", "INFO"),
            log_file=log_cfg.get("file", "run.log"),
            prompt_text=raw.get("prompt_text", ""),
            generate_count=int(conc_cfg.get("generate_count", 3)),
            scene_dir_name=dirs_cfg.get("scene", "场景图"),
            output_dir_name=dirs_cfg.get("output", "最终成品"),
            max_concurrent=int(conc_cfg.get("max_concurrent_tasks", 5)),
            max_retries=int(conc_cfg.get("max_retries", 3)),
            poll_interval=int(conc_cfg.get("poll_interval_seconds", 10)),
            max_wait=int(conc_cfg.get("max_wait_seconds", 600)),
            watch_interval=int(conc_cfg.get("watch_interval_seconds", 30)),
            instance_type=conc_cfg.get("instance_type", "lite"),
            max_folder_failures=int(conc_cfg.get("max_folder_failures", 5)),
            expected_white_count=int(conc_cfg.get("expected_white_count", 0)),
            node_mapping=raw.get("node_mapping", {}),
            node_discovery=raw.get("node_discovery", {}),
        )
        cfg.validate()
        return cfg

    def validate(self) -> None:
        if not self.webapp_id:
            logger.error("config.json 缺少必填字段: webapp_id")
            sys.exit(1)
