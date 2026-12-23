import json
import os

from churn_cli import output
from churn_cli.output import CACHE_FILENAME, load_cache, save_cache


def test_save_cache_round_trip_leaves_no_temp_files(tmp_path):
    cache = {"readme": {"hash": "abc123"}}

    save_cache(str(tmp_path), cache)

    assert load_cache(str(tmp_path)) == cache
    assert os.listdir(tmp_path) == [CACHE_FILENAME]


def test_failed_replace_preserves_previous_cache(tmp_path, monkeypatch):
    previous = {"readme": {"hash": "old"}}
    save_cache(str(tmp_path), previous)

    def fail_replace(src, dst):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(output.os, "replace", fail_replace)
    save_cache(str(tmp_path), {"readme": {"hash": "new"}})

    with open(tmp_path / CACHE_FILENAME, encoding="utf-8") as f:
        assert json.load(f) == previous
    assert os.listdir(tmp_path) == [CACHE_FILENAME]


def test_unserializable_cache_preserves_previous_cache(tmp_path):
    previous = {"readme": {"hash": "old"}}
    save_cache(str(tmp_path), previous)

    save_cache(str(tmp_path), {"readme": {"hash": object()}})

    assert load_cache(str(tmp_path)) == previous
    assert os.listdir(tmp_path) == [CACHE_FILENAME]
