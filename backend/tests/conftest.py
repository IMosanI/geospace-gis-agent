"""Every API test uses a private store and never touches runtime user data."""

import pytest

from app.main import app
from app.store import Store, get_store


@pytest.fixture(autouse=True)
def isolated_store(tmp_path):
    store = Store(tmp_path / "test.sqlite3")
    app.dependency_overrides[get_store] = lambda: store
    yield store
    app.dependency_overrides.pop(get_store, None)
