import datetime
import logging
import os
import threading
import time
from enum import Enum, unique

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.core.config import AppConfig

logger = logging.getLogger("runninghub")


class RunningHubClient:
    # ── 常量 ──
    @unique
    class Status(Enum):
        SUCCESS = "SUCCESS"
        FAILED = "FAILED"
        RUNNING = "RUNNING"
        QUEUING = "QUEUING"
        TIMEOUT = "TIMEOUT"
        CANCELLED = "CANCELLED"
        DELETED = "DELETED"

    def __init__(self, cfg: AppConfig) -> None:
        self._cfg = cfg
        self._session = requests.Session()
        retry = Retry(
            total=cfg.max_retries,
            backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["HEAD", "GET", "OPTIONS", "POST"],
        )
        adapter = HTTPAdapter(max_retries=retry)
        self._session.mount("http://", adapter)
        self._session.mount("https://", adapter)

    def _headers(self, content_type: str | None = None) -> dict:
        h: dict = {"Authorization": f"Bearer {self._cfg.api_key}"}
        if content_type:
            h["Content-Type"] = content_type
        return h

    @staticmethod
    def _guess_mime(path: str) -> str:
        ext = os.path.splitext(path)[-1].lower()
        return {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".webp": "image/webp",
        }.get(ext, "application/octet-stream")

    def upload_image(self, image_path: str) -> str | None:
        """上传本地图片，返回服务器 fileName；失败返回 None。"""
        url = f"{self._cfg.base_url}/openapi/v2/media/upload/binary"
        file_name = os.path.basename(image_path)
        logger.info("[上传] 开始: %s", file_name)
        try:
            with open(image_path, "rb") as f:
                resp = self._session.post(
                    url,
                    headers=self._headers(),
                    files={"file": (file_name, f, self._guess_mime(image_path))},
                    timeout=120,
                )
            resp.raise_for_status()
            result = resp.json()
            if result.get("code") == 0:
                server_name = result["data"]["fileName"]
                logger.info("[上传] 成功: [%s] → %s", file_name, server_name)
                return server_name
            logger.error(
                "[上传] 失败 [%s]: code=%s, msg=%s",
                file_name,
                result.get("code"),
                result.get("message"),
            )
            return None
        except Exception:
            logger.exception("[上传] 异常 [%s]:", file_name)
            return None

    def submit_task(self, scene_fn: str, white_fns: list[str], node_map: dict) -> str | None:
        """提交生图任务，返回 taskId；失败返回 None。"""
        node_info_list = []
        # 1. 场景图
        scene_cfg = node_map.get("scene")
        if scene_cfg:
            node_info_list.append(
                {
                    "nodeId": scene_cfg["nodeId"],
                    "fieldName": scene_cfg["fieldName"],
                    "fieldValue": scene_fn,
                }
            )

        # 2. 白底图
        white_configs = node_map.get("white_bg", [])
        for i, cfg in enumerate(white_configs):
            fn = white_fns[i] if i < len(white_fns) else ""
            node_info_list.append(
                {
                    "nodeId": cfg["nodeId"],
                    "fieldName": cfg["fieldName"],
                    "fieldValue": fn,
                }
            )

        # 3. 提示词
        prompt_cfg = node_map.get("prompt")
        if prompt_cfg:
            node_info_list.append(
                {
                    "nodeId": prompt_cfg["nodeId"],
                    "fieldName": prompt_cfg["fieldName"],
                    "fieldValue": self._cfg.prompt_text,
                }
            )

        url = f"{self._cfg.base_url}/openapi/v2/run/ai-app/{self._cfg.webapp_id}"
        payload = {
            "nodeInfoList": node_info_list,
        }
        if self._cfg.instance_type:
            requested_type = self._cfg.instance_type.lower()
            payload["instanceType"] = requested_type
            payload["category"] = requested_type
            logger.info("[提交] 锁定资源模式: %s (双字段保障)", requested_type)

        try:
            resp = self._session.post(
                url, headers=self._headers("application/json"), json=payload, timeout=60
            )
            resp.raise_for_status()
            result = resp.json()
            if result.get("code") == 0 or result.get("taskId"):
                task_id = str(result.get("taskId") or result.get("data", {}).get("taskId", ""))
                if task_id:
                    logger.info("[提交] taskId=%s", task_id)
                    return task_id
            logger.error("[提交] 失败: %s", result)
            return None
        except Exception:
            logger.exception("[提交] 异常:")
            return None

    def poll_task(
        self,
        task_id: str,
        log_prefix: str,
        on_tick=None,
        stop_event: threading.Event | None = None,
    ) -> tuple[Status, list[str]]:
        """轮询任务状态。"""
        url = f"{self._cfg.base_url}/openapi/v2/query"
        payload = {"taskId": task_id}
        elapsed = 0
        logger.info(
            "[轮询%s] taskId=%s（间隔%ds, 最长%ds）",
            log_prefix,
            task_id,
            self._cfg.poll_interval,
            self._cfg.max_wait,
        )

        while elapsed < self._cfg.max_wait:
            for _ in range(self._cfg.poll_interval):
                if stop_event and stop_event.is_set():
                    return self.Status.TIMEOUT, []
                time.sleep(1)
            elapsed += self._cfg.poll_interval
            if on_tick:
                on_tick(elapsed)
            if stop_event and stop_event.is_set():
                return self.Status.TIMEOUT, []
            try:
                resp = self._session.post(
                    url,
                    headers=self._headers("application/json"),
                    json=payload,
                    timeout=30,
                )
                resp.raise_for_status()
                result = resp.json()
                error_code = result.get("errorCode")
                if error_code and str(error_code) != "0":
                    logger.error("[轮询%s] 报错: %s", log_prefix, result)
                    return self.Status.FAILED, []
                if result.get("code") not in (0, None, "0"):
                    logger.error("[轮询%s] 查询响应非预期: %s", log_prefix, result)
                    return self.Status.FAILED, []
                raw_status = result.get("status", "")
                if not raw_status:
                    logger.error("[轮询%s] 状态为空，任务可能已被删除", log_prefix)
                    return self.Status.FAILED, []
                status_val = str(raw_status).upper()
                logger.debug("[轮询%s] %ds → %s", log_prefix, elapsed, status_val)
                if status_val == self.Status.SUCCESS.value:
                    urls = [r["url"] for r in (result.get("results") or []) if "url" in r]
                    if not urls:
                        logger.warning("[轮询%s] SUCCESS 但无结果文件（可能余额不足）", log_prefix)
                        return self.Status.FAILED, []
                    logger.info("[轮询%s] 完成，%d 个文件", log_prefix, len(urls))
                    return self.Status.SUCCESS, urls
                elif status_val == self.Status.FAILED.value:
                    logger.error("[轮询%s] 失败: %s", log_prefix, result.get("errorMessage", ""))
                    return self.Status.FAILED, []
                elif status_val in (
                    self.Status.CANCELLED.value,
                    self.Status.DELETED.value,
                    self.Status.TIMEOUT.value,
                    "CANCEL",
                ):
                    logger.warning("[轮询%s] 任务已中断 (%s)", log_prefix, status_val)
                    return self.Status.FAILED, []
                else:
                    logger.info("[轮询%s] %s (已轮询 %ds)", log_prefix, status_val, elapsed)
            except Exception:
                logger.exception("[轮询%s] 请求异常，继续等待:", log_prefix)

        logger.warning("[轮询%s] 超时（>%ds），taskId=%s", log_prefix, self._cfg.max_wait, task_id)
        return self.Status.TIMEOUT, []

    def query_balance(self) -> str:
        """查询余额。"""
        url = f"{self._cfg.base_url}/uc/openapi/accountStatus"
        payload = {"apikey": self._cfg.api_key}
        try:
            resp = self._session.post(
                url, headers=self._headers("application/json"), json=payload, timeout=10
            )
            resp.raise_for_status()
            result = resp.json()
            if result.get("code") == 0 and "data" in result:
                data = result["data"]
                coins = data.get("remainCoins", "0")
                money = data.get("remainMoney", "0")
                return f"{coins} 币 | ￥{money}"
        except Exception as e:
            logger.debug("查询余额失败: %s", e)
        return ""

    def fetch_webapp_nodes(self) -> list[dict]:
        url = f"{self._cfg.base_url}/api/webapp/apiCallDemo"
        params = {"apiKey": self._cfg.api_key, "webappId": self._cfg.webapp_id}
        logger.info("[节点发现] 正在从 API 获取工作流节点列表...")
        try:
            resp = self._session.get(url, params=params, timeout=30)
            resp.raise_for_status()
            result = resp.json()
            if result.get("code") != 0:
                logger.error("[节点发现] API 错误: code=%s", result.get("code"))
                return []
            nodes = result.get("data", {}).get("nodeInfoList", [])
            logger.info("[节点发现] 获取到 %d 个可修改节点", len(nodes))
            for node in nodes:
                logger.debug(
                    "[调试|节点配置] ID: %s, 类型: %s, 描述: %s",
                    node.get("nodeId"),
                    node.get("fieldType"),
                    node.get("description"),
                )
            return nodes
        except Exception as e:
            logger.error("[节点发现] 请求异常: %s", e)
            return []

    def resolve_node_mapping(self) -> dict | None:
        logger.info("[节点映射] 启动自动发现...")
        nodes = self.fetch_webapp_nodes()
        if not nodes:
            logger.error("[节点映射] 无法获取节点列表，请检查网络或 API KEY")
            return None
        return self._auto_discover(nodes)

    def _auto_discover(self, nodes: list[dict]) -> dict | None:
        disc = self._cfg.node_discovery
        scene_kw = disc.get("scene_keyword", "场景").lower()
        white_kw = disc.get("white_bg_keyword", "白底").lower()
        prompt_kw = disc.get("prompt_keyword", "提示词").lower()

        scene_nodes = []
        white_nodes = []
        prompt_nodes = []

        for node in nodes:
            desc = (
                (node.get("description") or "") + " " + (node.get("descriptionEn") or "")
            ).lower()
            ftype = node.get("fieldType", "")
            nid = node.get("nodeId", "")
            fname = node.get("fieldName", "")

            info = {
                "nodeId": nid,
                "fieldName": fname or ("image" if ftype == "IMAGE" else "text"),
            }

            if ftype == "IMAGE":
                if scene_kw in desc:
                    scene_nodes.append(info)
                elif white_kw in desc:
                    white_nodes.append(info)
            elif ftype in ("STRING", "TEXT"):
                if prompt_kw in desc:
                    prompt_nodes.append(info)

        errors = []
        if len(scene_nodes) != 1:
            errors.append(f"场景图节点应恰好1个，实际 {len(scene_nodes)} 个")
        if not white_nodes:
            errors.append("未匹配到任何白底图节点")
        if len(prompt_nodes) != 1:
            errors.append(f"提示词节点应恰好1个，实际 {len(prompt_nodes)} 个")

        if errors:
            for msg in errors:
                logger.error("[节点发现] %s", msg)
            return None

        return {
            "scene": scene_nodes[0],
            "white_bg": white_nodes,
            "prompt": prompt_nodes[0],
        }

    def download_and_save(
        self,
        urls: list[str],
        save_dir: str,
        product_name: str,
        scene_name: str,
        gen_idx: int,
        scene_idx: int = 0,
    ) -> None:
        os.makedirs(save_dir, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        for i, url in enumerate(urls):
            fname = ""
            try:
                ext = os.path.splitext(url.split("?")[0])[-1].lower() or ".png"
                suffix = f"_{i + 1}" if len(urls) > 1 else ""
                if scene_idx > 0:
                    fname = (
                        f"{product_name}_第{scene_idx}张场景图({scene_name})"
                        f"_第{gen_idx}次抽卡_{ts}{suffix}{ext}"
                    )
                else:
                    fname = f"{product_name}_{scene_name}_第{gen_idx}次抽卡_{ts}{suffix}{ext}"
                save_path = os.path.join(save_dir, fname)
                resp = self._session.get(url, timeout=120, stream=True)
                resp.raise_for_status()
                with open(save_path, "wb") as f:
                    for chunk in resp.iter_content(8192):
                        f.write(chunk)
                logger.info("[下载] 成功: [%s]", fname)
            except Exception:
                logger.exception("[下载] 失败 [%s]:", fname or url)
