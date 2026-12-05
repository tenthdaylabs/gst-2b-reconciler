import pytest

from gst2b.samples.generate import generate


@pytest.fixture(scope="session")
def sample(tmp_path_factory):
    d = tmp_path_factory.mktemp("sample")
    return generate(d)
