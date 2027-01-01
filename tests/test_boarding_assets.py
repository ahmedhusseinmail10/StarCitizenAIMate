import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from boarding_assets import restore


def test_restore_preflights_required_assets_and_supports_optional_replays(tmp_path):
    pack = tmp_path / "boarding"
    pack.mkdir()
    (pack / "local-assets.json").write_text(json.dumps({
        "version": 1, "runtime": ["a/one.jpg", "b/two.wav"], "test": ["test/case.png"]
    }))
    source = tmp_path / "source"
    for name in ("a/one.jpg", "b/two.wav"):
        image = source / name
        image.parent.mkdir(parents=True)
        image.write_bytes(b"test")
    assert restore(pack, source, include_tests=True) == 1
    assert not (pack / "a").exists()
    assert restore(pack, source) == 0
    assert (pack / "a/one.jpg").read_bytes() == b"test"
    assert restore(pack) == 0
    assert restore(pack, include_tests=True) == 1


@pytest.mark.parametrize("name", ["../outside.jpg", "a/script.py"])
def test_asset_manifest_rejects_unexpected_paths(tmp_path, name):
    (tmp_path / "local-assets.json").write_text(json.dumps({"version": 1, "runtime": [name], "test": []}))
    with pytest.raises(ValueError):
        restore(tmp_path)
