"""AppConfig 加载和验证测试。"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.core.config import AppConfig


class TestAppConfigFromFile:
    def test_load_valid_config(self, sample_config):
        cfg = AppConfig.from_file(sample_config)
        assert cfg.api_key == "test_key_12345"
        assert cfg.webapp_id == "wapp_test"
        assert cfg.base_url == "https://www.runninghub.cn"
        assert cfg.log_level == "DEBUG"
        assert cfg.prompt_text == "test prompt"
        assert cfg.generate_count == 2
        assert cfg.max_concurrent == 3
        assert cfg.max_retries == 2
        assert cfg.poll_interval == 5
        assert cfg.max_wait == 30
        assert cfg.watch_interval == 10
        assert cfg.instance_type == "lite"
        assert cfg.max_folder_failures == 3

    def test_missing_webapp_id_exits(self, tmp_path):
        cfg_data = {"api_key": "test"}
        path = tmp_path / "bad_config.json"
        path.write_text(json.dumps(cfg_data), encoding="utf-8")
        with pytest.raises(SystemExit):
            AppConfig.from_file(str(path))

    def test_missing_config_file_exits(self):
        with pytest.raises(SystemExit):
            AppConfig.from_file("/nonexistent/config.json")

    def test_invalid_json_exits(self, tmp_path):
        path = tmp_path / "bad.json"
        path.write_text("{invalid json}", encoding="utf-8")
        with pytest.raises(SystemExit):
            AppConfig.from_file(str(path))

    def test_frozen_dataclass(self, sample_config):
        cfg = AppConfig.from_file(sample_config)
        with pytest.raises(AttributeError):
            cfg.api_key = "new_key"


class TestAppConfigDefaults:
    def test_default_values(self):
        cfg = AppConfig()
        assert cfg.api_key == ""
        assert cfg.webapp_id == ""
        assert cfg.base_url == "https://www.runninghub.cn"
        assert cfg.log_level == "INFO"
        assert cfg.generate_count == 3
        assert cfg.max_concurrent == 5
        assert cfg.instance_type == "lite"
