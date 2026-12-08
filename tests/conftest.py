import pytest

from undertherug.config import Config
from undertherug.hubs import HubRegistry
from undertherug.sources import FixtureSource

from .scenario import BASE_TS, build


@pytest.fixture
def scenario_source():
    txs, labels = build()
    return FixtureSource(txs, labels)


@pytest.fixture
def cfg():
    return Config()


@pytest.fixture
def hubs():
    return HubRegistry.load()


@pytest.fixture
def now():
    return BASE_TS + 7 * 86_400
