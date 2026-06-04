"""BatchProcessor 工具方法测试：指纹、文件过滤、产品扫描。"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.core.config import AppConfig
from src.processor.batch import BatchProcessor


class TestGetImageFiles:
    def test_returns_sorted_image_files(self, sample_watch_dir):
        scene_dir = os.path.join(sample_watch_dir, "场景图")
        files = BatchProcessor.get_image_files(scene_dir)
        assert len(files) == 2
        basenames = [os.path.basename(f) for f in files]
        assert basenames == ["01.png", "02.png"]

    def test_excludes_non_image_files(self, tmp_path):
        (tmp_path / "readme.txt").write_text("hello")
        (tmp_path / "photo.jpg").write_bytes(b"\xff\xd8\xff")
        files = BatchProcessor.get_image_files(str(tmp_path))
        assert len(files) == 1
        assert files[0].endswith(".jpg")

    def test_nonexistent_dir_returns_empty(self):
        assert BatchProcessor.get_image_files("/nonexistent") == []

    def test_supported_extensions(self, tmp_path):
        for ext in [".jpg", ".jpeg", ".png", ".webp"]:
            (tmp_path / f"img{ext}").write_bytes(b"fake")
        (tmp_path / "doc.pdf").write_bytes(b"fake")
        files = BatchProcessor.get_image_files(str(tmp_path))
        assert len(files) == 4


class TestListAllProducts:
    def test_excludes_scene_and_output_dirs(self, sample_watch_dir):
        cfg = AppConfig(scene_dir_name="场景图", output_dir_name="最终成品")
        products = BatchProcessor.list_all_products(sample_watch_dir, cfg)
        names = [os.path.basename(p) for p in products]
        assert "场景图" not in names
        assert "最终成品" not in names
        assert "产品A" in names
        assert "产品B" in names

    def test_excludes_hidden_dirs(self, tmp_path):
        (tmp_path / ".hidden").mkdir()
        (tmp_path / "visible").mkdir()
        cfg = AppConfig()
        products = BatchProcessor.list_all_products(str(tmp_path), cfg)
        names = [os.path.basename(p) for p in products]
        assert ".hidden" not in names
        assert "visible" in names

    def test_sorted_output(self, sample_watch_dir):
        cfg = AppConfig(scene_dir_name="场景图", output_dir_name="最终成品")
        products = BatchProcessor.list_all_products(sample_watch_dir, cfg)
        names = [os.path.basename(p) for p in products]
        assert names == sorted(names)


class TestFileFingerprint:
    def test_same_file_same_fingerprint(self, tmp_path):
        f = tmp_path / "test.jpg"
        f.write_bytes(b"\xff\xd8\xff" + b"\x00" * 100)
        fp1 = BatchProcessor._file_fp(str(f))
        fp2 = BatchProcessor._file_fp(str(f))
        assert fp1 == fp2
        assert len(fp1) == 64  # SHA256 hex

    def test_different_content_different_fingerprint(self, tmp_path):
        f1 = tmp_path / "a.jpg"
        f2 = tmp_path / "b.jpg"
        f1.write_bytes(b"content_a")
        f2.write_bytes(b"content_b")
        assert BatchProcessor._file_fp(str(f1)) != BatchProcessor._file_fp(str(f2))

    def test_nonexistent_file_returns_empty(self):
        assert BatchProcessor._file_fp("/nonexistent") == ""

    def test_empty_file_returns_special(self, tmp_path):
        f = tmp_path / "empty.jpg"
        f.write_bytes(b"")
        assert BatchProcessor._file_fp(str(f)) == "empty"


class TestWhitesForScene:
    def test_valid_mapping(self):
        whites = ["a.jpg", "b.jpg", "c.jpg"]
        mapping = {1: [1, 3], 2: [2]}
        result = BatchProcessor._whites_for_scene(whites, 1, mapping, 2)
        assert result == ["a.jpg", "c.jpg"]

    def test_missing_scene_returns_empty(self):
        whites = ["a.jpg"]
        mapping = {1: [1]}
        result = BatchProcessor._whites_for_scene(whites, 2, mapping, 1)
        assert result == []

    def test_empty_mapping_returns_empty(self):
        result = BatchProcessor._whites_for_scene(["a.jpg"], 1, {}, 1)
        assert result == []

    def test_out_of_range_index_returns_empty(self):
        whites = ["a.jpg"]
        mapping = {1: [5]}
        result = BatchProcessor._whites_for_scene(whites, 1, mapping, 1)
        assert result == []
