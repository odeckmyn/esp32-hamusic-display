import re

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def no_external_metadata(aioclient_mock):
    """No network access: iTunes, Deezer and Radio France answer "nothing found" by default."""
    aioclient_mock.get(re.compile(r"https://itunes\.apple\.com/.*"), json={"results": []})
    aioclient_mock.get(re.compile(r"https://api\.deezer\.com/.*"), json={"data": []})
    aioclient_mock.get(re.compile(r"https://api\.radiofrance\.fr/.*"), json={"steps": {}, "levels": []})
    yield aioclient_mock
