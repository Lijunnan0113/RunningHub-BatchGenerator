import datetime
import json
import logging
import os
import threading

logger = logging.getLogger("runninghub")


class StateManager:
    """
    封装 state.json 的所有读写操作。
    - 内存缓存（_cache）避免频繁磁盘 I/O
    - 锁由内部管理，外部无需关心
    - 原子写入（os.replace）防数据损坏
    """

    _EMPTY: dict = {"products": {}, "active_tasks": [], "completed_sigs": []}

    def __init__(self, path: str) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._cache: dict | None = None

    # ── 内部原语 ──

    def _get(self) -> dict:
        """必须在持有 _lock 的情况下调用。"""
        if self._cache is None:
            self._cache = self._load_from_disk()
        return self._cache

    def _load_from_disk(self) -> dict:
        if not os.path.isfile(self._path):
            return {
                k: v.copy() if isinstance(v, (dict, list)) else v for k, v in self._EMPTY.items()
            }
        try:
            with open(self._path, encoding="utf-8") as f:
                data = json.load(f)
            data.setdefault("products", {})
            data.setdefault("active_tasks", [])
            data.setdefault("completed_sigs", [])
            return data
        except Exception:
            logger.exception("state.json 读取异常，视为空状态。")
            return {
                k: v.copy() if isinstance(v, (dict, list)) else v for k, v in self._EMPTY.items()
            }

    def _flush(self) -> None:
        """原子写回磁盘（必须在持有 _lock 的情况下调用）。"""
        if self._cache is None:
            return
        tmp = self._path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._cache, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self._path)
        except Exception:
            logger.exception("state.json 原子化写入失败！")
            try:
                os.remove(tmp)
            except OSError:
                pass

    # ── 产品历史 ──

    def get_history(self) -> dict:
        with self._lock:
            return dict(self._get()["products"])

    def mark_history(self, name: str, status: str, extra: dict | None = None) -> None:
        with self._lock:
            state = self._get()
            entry: dict = {
                "status": status,
                "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
            if extra:
                entry.update(extra)
            state["products"][name] = entry
            self._flush()
        logger.info("[历史] '%s' → %s", name, status)

    # ── 活跃任务 ──

    def add_active_task(
        self,
        task_id: str,
        product_name: str,
        scene_name: str,
        gen_idx: int,
        scene_idx: int = 0,
        task_sig: str = "",
    ) -> None:
        with self._lock:
            state = self._get()
            records = state["active_tasks"]
            if not any(r.get("task_id") == task_id for r in records):
                records.append(
                    {
                        "task_id": task_id,
                        "product_name": product_name,
                        "scene_name": scene_name,
                        "gen_idx": gen_idx,
                        "scene_idx": scene_idx,
                        "task_sig": task_sig,
                        "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    }
                )
                self._flush()

    def remove_active_task(self, task_id: str) -> None:
        with self._lock:
            state = self._get()
            before = len(state["active_tasks"])
            state["active_tasks"] = [
                r for r in state["active_tasks"] if r.get("task_id") != task_id
            ]
            if len(state["active_tasks"]) != before:
                self._flush()

    def get_active_task_id(self, product_name: str, scene_name: str, gen_idx: int) -> str | None:
        with self._lock:
            for r in self._get()["active_tasks"]:
                if (
                    r.get("product_name") == product_name
                    and r.get("scene_name") == scene_name
                    and r.get("gen_idx") == gen_idx
                ):
                    return r.get("task_id")
        return None

    def get_active_tasks(self) -> list:
        with self._lock:
            return list(self._get()["active_tasks"])

    def set_active_tasks(self, records: list) -> None:
        with self._lock:
            self._get()["active_tasks"] = records
            self._flush()

    # ── 完成指纹 ──

    def is_completed(self, sig: str) -> bool:
        with self._lock:
            return sig in self._get()["completed_sigs"]

    def record_completed(self, sig: str) -> None:
        with self._lock:
            state = self._get()
            if sig not in state["completed_sigs"]:
                state["completed_sigs"].append(sig)
                self._flush()
