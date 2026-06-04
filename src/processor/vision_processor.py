import os
from typing import Any

from src.core.logger import logger
from src.vision.extractor import FeatureExtractor
from src.vision.sorter import ImageSorter


class VisionProcessor:
    """
    视觉流水线处理器。
    负责协调模型加载、扫描目录结构、提取特征并下发调度任务的运行状态。
    """

    def __init__(self, model_dir: str, ui_delegate: Any = None):
        self.ui = ui_delegate
        self.extractor = None
        self.model_dir = model_dir
        self.valid_exts = (".jpg", ".jpeg", ".png", ".bmp", ".webp")
        self._stopped = False

    def stop(self) -> None:
        self._stopped = True

    def _update_ui(
        self, status: str, count: int = 0, total: int = 0, current_item: str = ""
    ) -> None:
        """安全地回调更新 UI 看板状态"""
        if self.ui and hasattr(self.ui, "update_vision_state"):
            self.ui.update_vision_state(status, count, total, current_item)

    def run_image_sorting(
        self, template_dir: str, target_root: str, exclude_names: list = None
    ) -> None:
        """
        执行排序自动化流程。
        """
        self._stopped = False
        if not os.path.isdir(template_dir):
            logger.error("[!] 模板目录不存在: %s", template_dir)
            return
        if not os.path.isdir(target_root):
            logger.error("[!] 目标父目录不存在: %s", target_root)
            return

        self._update_ui("加载图像识别模型中...", 0, 0, "模型加载")

        # 1. 懒加载预置提取器
        if self.extractor is None:
            try:
                self.extractor = FeatureExtractor(self.model_dir)
            except Exception as e:
                logger.error("[!] 启动模型失败, 终止运行: %s", e)
                return

        if self._stopped:
            return

        # 2. 读取并处理模板目录
        self._update_ui("提取模板参考图特征...", 0, 0, "参考图")
        template_paths = sorted(
            [
                os.path.join(template_dir, f)
                for f in os.listdir(template_dir)
                if f.lower().endswith(self.valid_exts)
            ]
        )

        if not template_paths:
            logger.error("[!] 未在模板目录下找到支持的图片格式。")
            return

        template_imgs = [os.path.basename(p) for p in template_paths]
        # 给模板打底重命名至纯数字
        template_paths = ImageSorter.rename_files_to_numbers(template_dir, template_imgs)
        template_features = self.extractor.extract_features(template_paths)
        logger.info("[*] 成功构建模板特征空间: %s", list(template_features.shape))

        # 3. 收集所有目标目录
        target_folders = []
        exclude_names = exclude_names or []
        for root, dirs, files in os.walk(target_root):
            if self._stopped:
                logger.warning("任务已被终止 (扫描目标目录阶段)。")
                return

            # 排除模板自身、场景图目录、成品目录及其子目录
            folder_name = os.path.basename(root)
            if (
                os.path.abspath(root) == os.path.abspath(template_dir)
                or folder_name in exclude_names
            ):
                dirs[:] = []  # 关键：防止继续深入扫描子目录
                continue

            has_images = any(f.lower().endswith(self.valid_exts) for f in files)
            if has_images:
                target_folders.append(root)

        total_folders = len(target_folders)
        if total_folders == 0:
            logger.warning("[!] 所选父目录中未找到任何包含图片的子产品文件夹。")
            return

        logger.info("[*] 共扫描到待对齐产品目录: %d 个", total_folders)

        # 4. 循环批次进行图像特征分配和排序
        processed_count = 0
        for current_folder in target_folders:
            if self._stopped:
                logger.warning("用户主动打断了视觉流水线处理。")
                break

            self._update_ui(
                "匹配与排序...",
                processed_count,
                total_folders,
                os.path.basename(current_folder),
            )

            files = os.listdir(current_folder)
            target_imgs = sorted([f for f in files if f.lower().endswith(self.valid_exts)])
            if not target_imgs:
                continue

            target_paths = [os.path.join(current_folder, f) for f in target_imgs]
            target_features = self.extractor.extract_features(target_paths)

            # 使用 Sorter 算法接管比较与替换
            renamed_count = ImageSorter.match_and_rename(
                current_folder, target_imgs, target_features, template_features
            )
            processed_count += 1

            logger.info(
                "[√] 第 %d/%d 个产品完毕: %s (重命名: %d 图)",
                processed_count,
                total_folders,
                current_folder,
                renamed_count,
            )

        self._update_ui("全部自动化流程执行结束", processed_count, total_folders, "完成")
        logger.info("[完成] 视觉排序系统成功挂机结束，总计处理目标包数: %d。", processed_count)

    def run_single_folder(self, template_dir: str, target_folder: str) -> None:
        """
        供后台轮询(动态处理新生图任务)使用，对单一新文件夹进行对齐，
        执行完毕后主动释放提取器对象以节约显存。
        """
        self._stopped = False
        if not os.path.exists(target_folder):
            return

        has_images = any(f.lower().endswith(self.valid_exts) for f in os.listdir(target_folder))
        if not has_images:
            return

        self._update_ui("临时加载轻量级视觉模型...", 0, 1, "初始化...")
        logger.info("[特征分析] 正在分配模型用于新素材识别对齐...")

        try:
            extractor = FeatureExtractor(self.model_dir)

            # 使用提取器获取模板图特征
            template_paths = sorted(
                [
                    os.path.join(template_dir, f)
                    for f in os.listdir(template_dir)
                    if f.lower().endswith(self.valid_exts)
                ]
            )
            if not template_paths:
                logger.error("[!] 未能载入模板参考图，即将跳过对齐。")
                return

            template_imgs = [os.path.basename(p) for p in template_paths]
            template_paths = ImageSorter.rename_files_to_numbers(template_dir, template_imgs)
            template_features = extractor.extract_features(template_paths)

            self._update_ui("整理新生素材...", 1, 1, os.path.basename(target_folder))
            files = os.listdir(target_folder)
            target_imgs = sorted([f for f in files if f.lower().endswith(self.valid_exts)])
            target_paths = [os.path.join(target_folder, f) for f in target_imgs]
            target_features = extractor.extract_features(target_paths)

            r_count = ImageSorter.match_and_rename(
                target_folder, target_imgs, target_features, template_features
            )
            logger.info(
                "[√] 动态对齐成功: %s (重命名: %d 图)",
                os.path.basename(target_folder),
                r_count,
            )

        except Exception as e:
            logger.error("[!] 动态对齐流程失败: %s", e)
        finally:
            # 强行断开并清理上下文，释放模型显存
            if hasattr(self, "extractor"):
                self.extractor = None
            if "extractor" in dir():
                del extractor
