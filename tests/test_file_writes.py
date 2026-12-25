"""Settings, secrets and documents are replaced as a whole, also while a virus scanner holds the file (Windows)."""

from __future__ import annotations

import json
import os
import threading

import pytest

from aai.config import load_settings
from aai.storage import files


def test_a_file_that_is_held_for_a_moment_is_written_later(tmp_path, monkeypatch):
    s, real, refused = load_settings(tmp_path), os.replace, []

    def held(a, b):
        if len(refused) < 3:
            refused.append(a)
            raise PermissionError(13, "Permission denied")
        real(a, b)

    monkeypatch.setattr(files.os, "replace", held)
    monkeypatch.setattr(files.time, "sleep", lambda _: None)
    s.update({"reports": {"organization": "Roads Authority"}})
    assert len(refused) == 3
    assert load_settings(tmp_path).get("reports.organization") == "Roads Authority"
    assert [p.name for p in s.config_path.parent.iterdir()] == ["aai.json"]


def test_settings_that_could_not_be_saved_do_not_count(tmp_path, monkeypatch):
    s = load_settings(tmp_path)
    s.update({"reports": {"organization": "Before"}})

    def held(a, b):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(files.os, "replace", held)
    monkeypatch.setattr(files.time, "sleep", lambda _: None)
    with pytest.raises(PermissionError):
        s.update({"reports": {"organization": "After"}})
    assert s.get("reports.organization") == "Before"
    assert json.loads(s.config_path.read_text(encoding="utf-8"))["reports"]["organization"] == "Before"
    assert [p.name for p in s.config_path.parent.iterdir()] == ["aai.json"]


def test_two_people_who_save_at_the_same_moment_keep_both_changes(tmp_path):
    s, errors = load_settings(tmp_path), []

    def save(part: str, key: str, values: list) -> None:
        try:
            for v in values:
                s.update({part: {key: v}})
        except Exception as e:  # noqa: BLE001 - reported below
            errors.append(e)

    both = [threading.Thread(target=save, args=("reports", "organization", [f"Name {i}" for i in range(40)])),
            threading.Thread(target=save, args=("server", "session_hours", list(range(1, 41))))]
    for t in both:
        t.start()
    for t in both:
        t.join()
    saved = load_settings(tmp_path)
    assert not errors
    assert (saved.get("reports.organization"), saved.get("server.session_hours")) == ("Name 39", 40)
