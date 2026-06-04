import os
from typing import List

import torch
import torch.nn as nn
import torchvision.models as models
import torchvision.transforms as transforms
from PIL import Image

from src.core.logger import logger


class FeatureExtractor:
    """
    视觉特征提取器
    封装 PyTorch 深度学习模型，将图片转化为高维特征向量。
    未来可用于特征排序匹配，以及生成的图片和参考图对比评分判断。
    """

    def __init__(self, model_dir: str):
        # 1. 强制设定模型存放于项目根目录 models/ 下 (避免产生 hub/checkpoints 混乱目录)
        models_dir = os.path.join(model_dir, "models")
        os.makedirs(models_dir, exist_ok=True)
        model_path = os.path.join(models_dir, "efficientnet_b0.pth")

        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

        logger.info(
            "[*] 初始化视觉特征提取器 - Compute Device: %s",
            "GPU (CUDA)" if self.device.type == "cuda" else "CPU",
        )
        logger.info("[*] 正在加载视觉模型: %s", model_path)

        try:
            # 2. 如果本地不存在指定名称的文件，则手动下载 (并保持 clean 命名)
            if not os.path.exists(model_path):
                logger.info("[*] 本地未发现权重文件，开始从官方源拉取并存入 models/ ...")
                url = "https://download.pytorch.org/models/efficientnet_b0_rwightman-7f5810bc.pth"
                torch.hub.download_url_to_file(url, model_path)

            # 3. 手动载入模型
            efficientnet = models.efficientnet_b0(weights=None)
            state_dict = torch.load(model_path, map_location=self.device)
            efficientnet.load_state_dict(state_dict)
            self.model = nn.Sequential(*(list(efficientnet.children())[:-1]), nn.Flatten())
            self.model = self.model.to(self.device)
            self.model.eval()

            self.transform = transforms.Compose(
                [
                    transforms.Resize((224, 224)),
                    transforms.ToTensor(),
                    transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
                ]
            )
            logger.info("[*] 深度特征提取网络加载就绪。")
        except Exception as e:
            logger.exception("[!] 加载视觉模型失败引发异常: %s", e)
            raise e

    def extract_features(self, image_paths: List[str]) -> torch.Tensor:
        """
        批量解析给定文件路径列，并返回联合特征 Tensor。
        """
        features: List[torch.Tensor] = []
        with torch.no_grad():
            for idx, path in enumerate(image_paths):
                try:
                    with Image.open(path) as img:
                        img_rgb = img.convert("RGB")
                    img_t = self.transform(img_rgb).unsqueeze(0).to(self.device)
                    feat = self.model(img_t)
                    features.append(feat.squeeze())
                except Exception as e:
                    logger.warning(
                        "[!] 特征解析警告 => 处理图片失败 %s: %s",
                        os.path.basename(path),
                        e,
                    )
                    # 提供全零占位特征以避免后续矩阵计算对不齐
                    features.append(torch.zeros(1280).to(self.device))

        if len(features) == 0:
            return torch.empty((0, 1280)).to(self.device)
        return torch.stack(features)
