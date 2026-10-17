import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from core import models  # noqa: F401  (테이블 등록)
from core.db import Base, make_session_factory


@pytest.fixture
def session():
    engine = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with make_session_factory(engine)() as s:
        yield s
