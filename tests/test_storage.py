import json
from unittest.mock import patch

import pytest
from backend.session.storage import InvalidIdentifier, atomic_write_json, json_path


@pytest.mark.parametrize("identifier", ["../secret", "/tmp/secret", "..", "a/b", "a\\b", "", "a.b"])
def test_unsafe_ids_are_rejected(tmp_path, identifier):
    with pytest.raises(InvalidIdentifier):
        json_path(tmp_path, identifier)


def test_symlink_cannot_escape_storage(tmp_path):
    root = tmp_path / "store"
    root.mkdir()
    (root / "secret.json").symlink_to(tmp_path / "outside.json")
    with pytest.raises(InvalidIdentifier):
        json_path(root, "secret")


def test_failed_replace_keeps_original_json_and_cleans_temporary(tmp_path):
    path = tmp_path / "entry.json"
    atomic_write_json(path, {"message": "中文"})
    with patch("backend.session.storage.os.replace", side_effect=OSError("disk failure")):
        with pytest.raises(OSError):
            atomic_write_json(path, {"message": "replacement"})
    assert json.loads(path.read_text()) == {"message": "中文"}
    assert list(tmp_path.iterdir()) == [path]


def test_unserializable_data_does_not_damage_previous_file(tmp_path):
    path = tmp_path / "entry.json"
    atomic_write_json(path, {"ok": True})
    with pytest.raises(TypeError):
        atomic_write_json(path, {"invalid": object()})
    assert json.loads(path.read_text()) == {"ok": True}
