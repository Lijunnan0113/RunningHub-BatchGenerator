"""StateManager 读写与持久化测试。"""

import os
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.core.state import StateManager


class TestStateManagerBasic:
    def test_empty_state_on_first_load(self, sample_state_path):
        sm = StateManager(sample_state_path)
        assert sm.get_history() == {}
        assert sm.get_active_tasks() == []

    def test_mark_and_get_history(self, sample_state_path):
        sm = StateManager(sample_state_path)
        sm.mark_history("ProductA", "success", {"fingerprint": "abc123"})
        history = sm.get_history()
        assert "ProductA" in history
        assert history["ProductA"]["status"] == "success"
        assert history["ProductA"]["fingerprint"] == "abc123"

    def test_completed_fingerprint(self, sample_state_path):
        sm = StateManager(sample_state_path)
        assert not sm.is_completed("sig_001")
        sm.record_completed("sig_001")
        assert sm.is_completed("sig_001")
        # no duplicate
        sm.record_completed("sig_001")

    def test_active_task_lifecycle(self, sample_state_path):
        sm = StateManager(sample_state_path)
        sm.add_active_task("task_001", "ProductA", "01", 1, scene_idx=1, task_sig="sig_x")
        tasks = sm.get_active_tasks()
        assert len(tasks) == 1
        assert tasks[0]["task_id"] == "task_001"

        found = sm.get_active_task_id("ProductA", "01", 1)
        assert found == "task_001"

        sm.remove_active_task("task_001")
        assert sm.get_active_tasks() == []

    def test_no_duplicate_active_tasks(self, sample_state_path):
        sm = StateManager(sample_state_path)
        sm.add_active_task("task_001", "ProductA", "01", 1)
        sm.add_active_task("task_001", "ProductA", "01", 1)
        assert len(sm.get_active_tasks()) == 1


class TestStateManagerPersistence:
    def test_data_survives_reload(self, sample_state_path):
        sm1 = StateManager(sample_state_path)
        sm1.mark_history("ProductX", "success")
        sm1.record_completed("sig_persist")
        sm1.add_active_task("task_p", "ProductX", "01", 1)

        sm2 = StateManager(sample_state_path)
        assert "ProductX" in sm2.get_history()
        assert sm2.is_completed("sig_persist")
        assert len(sm2.get_active_tasks()) == 1

    def test_corrupted_state_file_recovers(self, sample_state_path):
        with open(sample_state_path, "w", encoding="utf-8") as f:
            f.write("{corrupted json!!!}")
        sm = StateManager(sample_state_path)
        assert sm.get_history() == {}
        assert sm.get_active_tasks() == []

    def test_atomic_write_no_tmp_residual(self, sample_state_path):
        sm = StateManager(sample_state_path)
        sm.mark_history("TestProduct", "success")
        assert not os.path.exists(sample_state_path + ".tmp")

    def test_set_active_tasks(self, sample_state_path):
        sm = StateManager(sample_state_path)
        records = [
            {"task_id": "t1", "product_name": "P1", "scene_name": "s", "gen_idx": 1},
            {"task_id": "t2", "product_name": "P2", "scene_name": "s", "gen_idx": 2},
        ]
        sm.set_active_tasks(records)
        assert len(sm.get_active_tasks()) == 2


class TestStateManagerConcurrency:
    def test_concurrent_writes_no_crash(self, sample_state_path):
        sm = StateManager(sample_state_path)
        errors = []

        def writer(prefix, count):
            try:
                for i in range(count):
                    sm.mark_history(f"{prefix}_{i}", "success")
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=writer, args=(f"T{t}", 20)) for t in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0
        history = sm.get_history()
        assert len(history) == 80
