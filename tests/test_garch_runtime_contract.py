"""Required forecast runtime is explicit and importable, not an optional skip."""
from pathlib import Path
from importlib import import_module,metadata
import pytest

ROOT=Path(__file__).resolve().parents[1]
PINS={'arch':'8.0.0','statsmodels':'0.14.6','patsy':'1.0.2'}

@pytest.mark.parametrize('name,version',PINS.items())
def test_forecast_dependency_is_pinned_in_base_and_hash_lock(name,version):
    assert f'{name}=={version}' in (ROOT/'requirements/runtime-py314.lock.txt').read_text()
    assert f'{name}=={version} --hash=sha256:' in (ROOT/'requirements/garch-py314.hashes.txt').read_text()

@pytest.mark.parametrize('name,version',PINS.items())
def test_real_runtime_import_matches_reviewed_pin(name,version):
    import_module(name)
    assert metadata.version(name)==version
