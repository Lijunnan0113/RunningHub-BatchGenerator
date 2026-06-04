import os
import uuid
from typing import Dict, List, Optional

import torch
from scipy.optimize import linear_sum_assignment
from torch.nn.functional import cosine_similarity

from src.core.logger import logger


class ImageSorter:
    """
    负责执行目标文件夹内容相较于模板参考图的匹配计算，以及安全的防碰撞重命名。
    """

    @staticmethod
    def rename_files_to_numbers(
        folder: str, img_names: List[str], match_dict: Optional[Dict[int, int]] = None
    ) -> List[str]:
        """
        安全的隔离重命名策略，使用 uuid 防止同名覆盖被操作系统丢弃。
        """
        temp_files = []
        for img in img_names:
            old_path = os.path.join(folder, img)
            ext = os.path.splitext(img)[1].lower()
            temp_name = f"__tmp_{uuid.uuid4().hex}{ext}"
            temp_path = os.path.join(folder, temp_name)
            try:
                os.rename(old_path, temp_path)
                temp_files.append((img, temp_name, ext))
            except Exception as e:
                logger.error("[!] UUID缓存转存失败 %s: %s", img, e)

        if match_dict is None:
            match_dict = {i: i for i in range(len(img_names))}

        assigned_values = list(match_dict.values())
        max_template_idx = max(assigned_values) if assigned_values else -1
        unmatched_counter = max_template_idx + 1

        new_paths = []
        for i, (orig_name, temp_name, ext) in enumerate(temp_files):
            if i in match_dict:
                seq_num = match_dict[i] + 1
            else:
                unmatched_counter += 1
                seq_num = unmatched_counter

            new_name = f"{seq_num:02d}{ext}"
            new_path = os.path.join(folder, new_name)
            temp_path = os.path.join(folder, temp_name)

            try:
                os.rename(temp_path, new_path)
                new_paths.append(new_path)
                if orig_name != new_name:
                    logger.info("       [对齐更名] %s -> %s", orig_name, new_name)
            except Exception as e:
                logger.error("[!] 最终命名还原失败 %s => %s: %s", temp_name, new_name, e)

        return new_paths

    @classmethod
    def match_and_rename(
        cls,
        folder: str,
        target_imgs: List[str],
        target_features: torch.Tensor,
        template_features: torch.Tensor,
    ) -> int:
        """
        评估两组特征空间距离，运用匈牙利算法获得最佳二分图分配权重解，
        如果匹配成功，则运用映射关系重命名。
        """
        M: int = target_features.size(0)
        N: int = template_features.size(0)

        if M == 0 or N == 0:
            logger.warning(
                "[!] 由于 %s 特征提取张量为空，无法进行多维算法比较，系统将降级为普通顺序编排。",
                folder,
            )
            cls.rename_files_to_numbers(folder, target_imgs, None)
            return len(target_imgs)

        cost_matrix: torch.Tensor = torch.zeros((M, N))
        for i in range(M):
            for j in range(N):
                cost = (
                    1.0
                    - cosine_similarity(
                        target_features[i].unsqueeze(0),
                        template_features[j].unsqueeze(0),
                    ).item()
                )
                cost_matrix[i, j] = cost

        row_ind, col_ind = linear_sum_assignment(cost_matrix.cpu().numpy())
        match_dict = {r: c for r, c in zip(row_ind, col_ind)}

        cls.rename_files_to_numbers(folder, target_imgs, match_dict)
        return len(target_imgs)
