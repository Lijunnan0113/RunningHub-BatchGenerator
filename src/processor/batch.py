import concurrent.futures
import hashlib
import json
import logging
import os
import threading
import time

from src.api.runninghub import RunningHubClient
from src.core.config import AppConfig
from src.core.state import StateManager
from src.ui.dashboard import DashboardUI

logger = logging.getLogger("runninghub")


class BatchProcessor:
    """
    主业务逻辑：监听目录 → 处理产品 → 并发生图。
    """

    SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}

    def __init__(
        self,
        cfg: AppConfig,
        client: RunningHubClient,
        state: StateManager,
        ui: DashboardUI,
    ) -> None:
        self._cfg = cfg
        self._client = client
        self._state = state
        self._ui = ui
        self._stop = threading.Event()
        self._polling_task_ids = set()
        self._polling_lock = threading.RLock()
        self._expected_white_count = cfg.expected_white_count
        # 记录启动时已有的文件夹，并强制归一化路径，避免 Windows 路径比对失效
        self._initial_products = {
            os.path.abspath(p) for p in self.list_all_products(cfg.watch_dir, cfg)
        }

    def stop(self) -> None:
        self._stop.set()

    @classmethod
    def get_image_files(cls, folder: str) -> list[str]:
        if not os.path.isdir(folder):
            return []
        return [
            os.path.join(folder, f)
            for f in sorted(os.listdir(folder))
            if os.path.splitext(f)[-1].lower() in cls.SUPPORTED_EXTENSIONS
        ]

    @staticmethod
    def _file_fp(path: str) -> str:
        """生成文件内容指纹 (Head + Tail + Size)。"""
        if not os.path.exists(path):
            return ""
        try:
            st = os.stat(path)
            size = st.st_size
            if size == 0:
                return "empty"
            with open(path, "rb") as f:
                head = f.read(8192)
                if size > 8192:
                    f.seek(-min(size, 8192), 2)
                    tail = f.read(8192)
                else:
                    tail = b""
            raw = head + tail + str(size).encode() + os.path.basename(path).encode()
            return hashlib.sha256(raw).hexdigest()
        except Exception as e:
            logger.debug("[指纹] 提取失败 '%s': %s", path, e)
            return ""

    def _task_sig(self, white_fns: list[str], scene_fn: str, prompt: str, gen_idx: int) -> str:
        sorted_whites = sorted(white_fns)
        raw = "|".join(self._file_fp(p) for p in sorted_whites)
        raw += f"|{self._file_fp(scene_fn)}|{prompt}|{gen_idx}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _product_fp(self, product_dir: str, node_map: dict) -> str:
        whites = self.get_image_files(product_dir)
        scenes = self.get_image_files(self._cfg.scene_dir)
        raw = "W:" + ",".join(self._file_fp(w) for w in whites)
        raw += "S:" + ",".join(self._file_fp(s) for s in scenes)
        raw += (
            f"P:{self._cfg.prompt_text}|G:{self._cfg.generate_count}"
            f"|N:{len(node_map.get('white_bg', []))}"
        )
        raw += "|M:" + json.dumps(self._cfg.scene_mapping, sort_keys=True)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def run(self, node_map: dict) -> None:
        s = self._ui.state
        first_cycle = True
        bg_thread = threading.Thread(
            target=self._bg_recovery_loop,
            args=(node_map,),
            daemon=True,
            name="bg-recovery",
        )
        bg_thread.start()
        logger.info("[后台补漏] 守护线程已启动")

        while not self._stop.is_set():
            if first_cycle:
                s.phase = "补漏中"
                self._ui.refresh()
                self._process_active_tasks(node_map)
                first_cycle = False

            s.phase = "扫描中"
            self._ui.refresh()
            history = self._state.get_history()

            all_valid_products = self._get_all_valid_products()
            s.product_total = len(all_valid_products)

            new_products = self._scan(history)
            if new_products:
                for idx, product_dir in enumerate(all_valid_products, start=1):
                    if self._stop.is_set():
                        break

                    if product_dir not in new_products:
                        s.product_index = idx
                        continue

                    s.product_index = idx
                    self._ui.refresh()
                    self._process_product(product_dir, node_map)
            else:
                total = len(all_valid_products)
                s.current_product = ""
                s.product_index = total
                s.product_total = total
                logger.info("[扫描] 无新文件夹 (%d/%d)，等待中...", total, total)

            if not self._stop.is_set():
                s.phase = "等待中"
                s.active_slots = []
                self._ui.refresh()
                for _ in range(self._cfg.watch_interval):
                    if self._stop.is_set():
                        break
                    time.sleep(1)
        s.phase = "已停止"
        self._ui.refresh()

    def _upload_scenes_concurrently(self, scene_images: list[str]) -> dict[str, str]:
        """并发上传场景图并返回 [本地路径: 服务器文件名] 的映射。"""
        self._ui.state.phase = "上传场景图"
        self._ui.refresh()
        scene_fns = {}
        scene_fns_lock = threading.Lock()

        def _upload_scene(path: str) -> None:
            if self._stop.is_set():
                return
            fn = self._client.upload_image(path)
            if fn:
                with scene_fns_lock:
                    scene_fns[path] = fn

        with concurrent.futures.ThreadPoolExecutor(max_workers=self._cfg.max_concurrent) as exc:
            concurrent.futures.wait([exc.submit(_upload_scene, p) for p in scene_images])
        return scene_fns

    def _prepare_initial_tasks(
        self,
        scene_images: list[str],
        scene_fns: dict[str, str],
        raw_whites: list[str],
        node_map: dict,
    ) -> list[tuple]:
        """构建初始待处理任务列表。"""
        white_slot_count = len(node_map["white_bg"])
        scene_mapping = self._cfg.scene_mapping
        initial_tasks = []
        for scene_idx, scene_path in enumerate(scene_images, start=1):
            if scene_path not in scene_fns:
                continue
            scene_name = os.path.splitext(os.path.basename(scene_path))[0]
            scene_fn = scene_fns[scene_path]
            whites = self._whites_for_scene(raw_whites, scene_idx, scene_mapping, white_slot_count)
            if not whites:
                continue
            for gen_idx in range(1, self._cfg.generate_count + 1):
                initial_tasks.append((scene_idx, scene_name, scene_fn, scene_path, gen_idx, whites))
        return initial_tasks

    def _execute_generation_task(
        self,
        scene_idx: int,
        scene_name: str,
        scene_fn: str,
        scene_path: str,
        gen_idx: int,
        whites_for_this_scene: list[str],
        product_name: str,
        save_dir: str,
        white_upload_cache: dict,
        cache_lock: threading.Lock,
        counter_lock: threading.Lock,
        counter_ref: list[int],
        node_map: dict,
    ) -> bool:
        """执行单次生图任务流水线（上传白底、提交任务、轮询、下载）。"""
        if self._stop.is_set():
            return False
        s = self._ui.state
        log_prefix = f"|场景{scene_idx}-抽卡{gen_idx}"
        slot_label = f"场景{scene_idx}_第{gen_idx}次"
        self._ui.update_slot(slot_label, "排队中")
        try:
            # 1. 上传该任务所需的白底图
            white_fns = []
            for img in whites_for_this_scene:
                with cache_lock:
                    cached = white_upload_cache.get(img)
                if cached:
                    white_fns.append(cached)
                    continue
                fn = self._client.upload_image(img)
                if not fn:
                    return False
                with cache_lock:
                    white_upload_cache[img] = fn
                white_fns.append(fn)

            # 2. 检查排重（指纹）
            task_sig = self._task_sig(
                whites_for_this_scene, scene_path, self._cfg.prompt_text, gen_idx
            )
            if self._state.is_completed(task_sig):
                self._ui.update_slot(slot_label, "跳过")
                with counter_lock:
                    counter_ref[0] += 1
                    s.tasks_completed = counter_ref[0]
                    self._ui.refresh()
                return True

            # 3. 提交任务或恢复原有任务
            task_id = self._state.get_active_task_id(product_name, scene_name, gen_idx)
            if not task_id:
                self._ui.update_slot(slot_label, "提交中")
                task_id = self._client.submit_task(scene_fn, white_fns, node_map)
                if not task_id:
                    return False
                self._state.add_active_task(
                    task_id, product_name, scene_name, gen_idx, scene_idx, task_sig
                )

            # 4. 轮询
            self._ui.update_slot(slot_label, "轮询中", task_id=task_id)

            def _on_tick(elapsed):
                for slot in s.active_slots:
                    if slot["label"] == slot_label:
                        slot["elapsed"] = elapsed
                        break
                self._ui.refresh()

            with self._polling_lock:
                self._polling_task_ids.add(task_id)
            try:
                poll_status, urls = self._client.poll_task(
                    task_id, log_prefix, on_tick=_on_tick, stop_event=self._stop
                )
            finally:
                with self._polling_lock:
                    self._polling_task_ids.discard(task_id)

            # 5. 完成并下载
            if poll_status == self._client.Status.SUCCESS and urls:
                self._ui.update_slot(slot_label, "完成")
                self._client.download_and_save(
                    urls, save_dir, product_name, scene_name, gen_idx, scene_idx
                )
                self._state.remove_active_task(task_id)
                self._state.record_completed(task_sig)
                with counter_lock:
                    counter_ref[0] += 1
                    s.tasks_completed = counter_ref[0]
                    self._ui.refresh()
                self._ui.remove_slot(slot_label)
                self._ui.trigger_balance_refresh(self._client)
                return True
            return False
        except Exception:
            self._ui.update_slot(slot_label, "失败")
            return False

    @staticmethod
    def list_all_products(watch_dir: str, cfg: AppConfig) -> list[str]:
        excluded = {cfg.scene_dir_name, cfg.output_dir_name}
        try:
            entries = os.listdir(watch_dir)
        except Exception:
            return []

        paths = []
        for name in sorted(entries):
            if name.startswith(".") or name in excluded:
                continue
            full_path = os.path.join(watch_dir, name)
            if os.path.isdir(full_path):
                paths.append(full_path)
        return paths

    def _scan(self, history: dict) -> list[str]:
        all_paths = self.list_all_products(self._cfg.watch_dir, self._cfg)
        result = []
        now = time.time()
        for p in all_paths:
            name = os.path.basename(p)
            try:
                if now - os.path.getmtime(p) < 5:
                    continue
            except OSError:
                continue

            rec = history.get(name, {})
            if rec.get("status") == "success":
                if rec.get("fingerprint") == self._product_fp(p, self._cfg.node_map):
                    continue

            fail_count = rec.get("fail_count", 0)
            if fail_count >= self._cfg.max_folder_failures:
                continue

            result.append(p)
        return result

    def _get_all_valid_products(self) -> list[str]:
        return self.list_all_products(self._cfg.watch_dir, self._cfg)

    @staticmethod
    def _whites_for_scene(
        raw_whites: list, scene_idx: int, scene_mapping: dict, white_slot_count: int
    ) -> list[str]:
        if not scene_mapping or scene_idx not in scene_mapping:
            return []
        indices_1based = scene_mapping[scene_idx]
        result = []
        for idx in indices_1based:
            if 1 <= idx <= len(raw_whites):
                result.append(raw_whites[idx - 1])
            else:
                logger.warning("[跳过] 场景 %d 映射的第 %d 张图在当前目录不存在。", scene_idx, idx)
                return []
        return result

    def _process_product(self, product_dir: str, node_map: dict) -> None:
        product_name = os.path.basename(product_dir)
        s = self._ui.state

        # 动态后台 AI 对齐拦截 (仅针对挂机期间新放入的文件夹)
        norm_product_path = os.path.abspath(product_dir)
        if (
            self._cfg.do_align
            and self._cfg.template_dir
            and norm_product_path not in self._initial_products
        ):
            logger.info("[后台对齐] 发现新文件夹 '%s'，正在执行 AI 序列优化...", product_name)

            # --- 动态导入以优化启动速度 ---
            import torch

            from src.core.config import ROOT_DIR
            from src.processor.vision_processor import VisionProcessor
            # ---------------------------

            vp = VisionProcessor(model_dir=ROOT_DIR, ui_delegate=self._ui)
            vp.run_single_folder(self._cfg.template_dir, product_dir)
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

        raw_whites = self.get_image_files(product_dir)
        scene_images = self.get_image_files(self._cfg.scene_dir)

        exp = self._expected_white_count
        actual = len(raw_whites)
        if exp == 0 and actual > 0:
            self._expected_white_count = actual
            exp = actual
            logger.info("[自动] 锁定基准素材数为 %d (由产品 '%s' 自动触发)", exp, product_name)

        if exp > 0 and actual != exp:
            msg = f"素材数量不匹配 (期望 {exp}, 实际 {actual})"
            logger.warning("[拦截] 产品 '%s' %s", product_name, msg)
            self._state.mark_history(product_name, "failed", {"error": msg})
            self._ui.add_to_completed(product_name, "failed")
            return

        s.current_product = product_name
        s.folder_details = f"{len(raw_whites)}x白底 | {len(scene_images)}x场景"
        s.phase = "准备中"
        s.tasks_completed = 0
        s.tasks_total = 0
        s.active_slots = []
        self._ui.refresh()

        logger.info("[处理] 产品: %s", product_name)
        save_dir = os.path.join(self._cfg.output_root, product_name)
        os.makedirs(save_dir, exist_ok=True)
        white_upload_cache = {}
        cache_lock = threading.Lock()

        scene_fns = self._upload_scenes_concurrently(scene_images)
        initial_tasks = self._prepare_initial_tasks(scene_images, scene_fns, raw_whites, node_map)

        total_tasks = len(initial_tasks)
        counter_ref = [0]
        counter_lock = threading.Lock()
        s.phase = "生成中"
        s.tasks_total = total_tasks
        s.tasks_completed = 0
        s.active_slots = []
        self._ui.refresh()

        max_attempts = 2
        for attempt in range(1, max_attempts + 1):
            if self._stop.is_set():
                break
            with counter_lock:
                counter_ref[0] = 0
            current_tasks_to_run = []
            for t in initial_tasks:
                scene_idx, scene_name, scene_fn, scene_path, gen_idx, whites = t
                task_sig = self._task_sig(whites, scene_path, self._cfg.prompt_text, gen_idx)
                if self._state.is_completed(task_sig):
                    with counter_lock:
                        counter_ref[0] += 1
                else:
                    current_tasks_to_run.append(t)
            s.tasks_completed = counter_ref[0]
            self._ui.refresh()
            if not current_tasks_to_run:
                break

            with concurrent.futures.ThreadPoolExecutor(max_workers=self._cfg.max_concurrent) as exc:
                futs = [
                    exc.submit(
                        self._execute_generation_task,
                        *args,
                        product_name,
                        save_dir,
                        white_upload_cache,
                        cache_lock,
                        counter_lock,
                        counter_ref,
                        node_map,
                    )
                    for args in current_tasks_to_run
                ]
                concurrent.futures.wait(futs)
            if counter_ref[0] >= total_tasks:
                break

        completed_tasks = counter_ref[0]
        final_status = (
            "success"
            if completed_tasks == total_tasks
            else ("partial" if completed_tasks > 0 else "failed")
        )
        fp = self._product_fp(product_dir, node_map) if final_status == "success" else ""

        old_rec = self._state.get_history().get(product_name, {})
        old_fails = old_rec.get("fail_count", 0)
        new_fails = 0 if final_status == "success" else old_fails + 1

        self._state.mark_history(
            product_name,
            final_status,
            {
                "fingerprint": fp,
                "tasks_completed": completed_tasks,
                "tasks_total": total_tasks,
                "fail_count": new_fails,
            },
        )
        self._ui.add_to_completed(product_name, final_status)

    def _bg_recovery_loop(self, node_map: dict) -> None:
        """后台补漏循环，增加退出保护防止崩溃"""
        while not self._stop.is_set():
            try:
                active_tasks = self._state.get_active_tasks()
                with self._polling_lock:
                    if self._stop.is_set():
                        break
                    true_recovery = [
                        t for t in active_tasks if t.get("task_id") not in self._polling_task_ids
                    ]

                self._ui.state.pending_recovery_count = len(true_recovery)

                recovery_info = []
                for t in true_recovery[:5]:
                    tid_short = str(t.get("task_id", ""))[-4:]
                    recovery_info.append(f"[dim]#{tid_short}[/] {t.get('product_name', '')[:6]}")
                self._ui.state.pending_recovery_tasks = recovery_info

                if active_tasks:
                    self._process_active_tasks(node_map)

                for _ in range(self._cfg.poll_interval):
                    if self._stop.is_set():
                        return
                    time.sleep(1)
            except (AttributeError, RuntimeError):
                break
            except Exception:
                time.sleep(5)

    def _process_active_tasks(self, node_map: dict) -> None:
        records = self._state.get_active_tasks()
        if not records:
            return
        unfinished = []
        for i, rec in enumerate(records):
            if self._stop.is_set():
                unfinished.append(rec)
                continue
            task_id = rec.get("task_id")
            with self._polling_lock:
                if task_id in self._polling_task_ids:
                    unfinished.append(rec)
                    continue

            try:
                poll_status, urls = self._client.poll_task(task_id, "|补漏", stop_event=self._stop)
                if poll_status == self._client.Status.SUCCESS and urls:
                    save_dir = os.path.join(self._cfg.output_root, rec.get("product_name"))
                    self._client.download_and_save(
                        urls,
                        save_dir,
                        rec.get("product_name"),
                        rec.get("scene_name"),
                        rec.get("gen_idx"),
                        rec.get("scene_idx", 0),
                    )
                    if rec.get("task_sig"):
                        self._state.record_completed(rec.get("task_sig"))
                    self._ui.trigger_balance_refresh(self._client)
                elif poll_status in (
                    self._client.Status.RUNNING,
                    self._client.Status.QUEUING,
                ):
                    unfinished.append(rec)
            except Exception:
                unfinished.append(rec)
        self._state.set_active_tasks(unfinished)
