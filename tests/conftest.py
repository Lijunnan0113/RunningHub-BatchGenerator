"""Public fixtures."""

import json

import pytest


@pytest.fixture
def sample_config(tmp_path):
    cfg = {
        "api_key": "test_key_12345",
        "webapp_id": "wapp_test",
        "base_url": "https://www.runninghub.cn",
        "logging": {"level": "DEBUG", "file": "test.log"},
        "node_mapping": {
            "scene_node_id": "",
            "white_bg_node_ids": [],
            "prompt_node_id": "",
        },
        "node_discovery": {
            "scene_keyword": "场景",
            "white_bg_keyword": "白底",
            "prompt_keyword": "提示词",
        },
        "prompt_text": "test prompt",
        "dirs": {"scene": "场景图", "output": "最终成品"},
        "concurrency": {
            "instance_type": "lite",
            "generate_count": 2,
            "max_concurrent_tasks": 3,
            "max_retries": 2,
            "poll_interval_seconds": 5,
            "max_wait_seconds": 30,
            "watch_interval_seconds": 10,
            "max_folder_failures": 3,
        },
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(path)


@pytest.fixture
def sample_state_path(tmp_path):
    return str(tmp_path / "state.json")


@pytest.fixture
def sample_watch_dir(tmp_path):
    scene_dir = tmp_path / "场景图"
    scene_dir.mkdir()
    (scene_dir / "01.png").write_bytes(b"FAKE_PNG_scene_1")
    (scene_dir / "02.png").write_bytes(b"FAKE_PNG_scene_2")

    product_a = tmp_path / "产品A"
    product_a.mkdir()
    (product_a / "left.jpg").write_bytes(b"FAKE_JPG_white_1")
    (product_a / "right.jpg").write_bytes(b"FAKE_JPG_white_2")

    product_b = tmp_path / "产品B"
    product_b.mkdir()
    (product_b / "01.jpg").write_bytes(b"FAKE_JPG_white_3")

    output_dir = tmp_path / "最终成品"
    output_dir.mkdir()

    return str(tmp_path)
