import pytest
from app.config import Settings
from app.db import Database
from app.llm import MockLLM


@pytest.fixture
def cfg(tmp_path):
    return Settings(db_path=str(tmp_path / "t.db"), retry_backoff=0)


@pytest.fixture
def db(cfg):
    return Database(cfg.db_path)


@pytest.fixture
def llm():
    return MockLLM()
