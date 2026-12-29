import numpy as np

from kerkizo.editor import tile_cache


def test_readback_and_invalidation(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.setattr(tile_cache, "LIMIT", 2)
    path = tmp_path / "media"
    path.write_bytes(b"123")

    def key(i):
        return tile_cache.token((path, 0, "mono", None, 1, i), 300)

    name = key(0)
    image = np.zeros((342, 100), np.uint8)
    tile_cache.store(name, image)
    assert np.array_equal(tile_cache.read(name, 100), image)
    (tile_cache.directory() / name).write_bytes(b"x" * (32 + image.size))
    assert tile_cache.read(name, 100) is None
    path.write_bytes(b"456")
    assert key(0) != name
    assert tile_cache.read(key(0), 100) is None
    for i in range(5):
        tile_cache.store(key(i), image)
    assert len(list(tile_cache.directory().iterdir())) == 2
