import os

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from core import models  # noqa: F401  (테이블 등록)
from core.config import Settings
from core.db import Base, make_session_factory


@pytest.fixture
def session():
    engine = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with make_session_factory(engine)() as s:
        yield s


@pytest.fixture(autouse=True)
def isolated_settings():
    """테스트는 저장소 루트 .env 와 셸의 설정 환경 변수를 읽지 않는다 (값을 붙여 실행해도 결과가 같게).

    Settings(...) 가 _env_file 을 주지 않으면 None 으로 만든다 (model_config 의 env_file 은 그대로, 직접 _env_file 을 준 테스트도 그대로).
    Settings 필드 이름의 환경 변수(대소문자 무관)와 ELEVENLABS_* 는 지운다. 각 테스트의 monkeypatch.setenv 는 이 뒤라 그대로 동작한다.
    테스트의 monkeypatch 와 따로 두어, 테스트 중간의 monkeypatch.undo() 가 이 격리를 되돌리지 않게 한다.
    """
    init = Settings.__init__

    def no_dotenv(self, *args, **kwargs):
        kwargs.setdefault("_env_file", None)
        init(self, *args, **kwargs)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(Settings, "__init__", no_dotenv)
        fields = {name.upper() for name in Settings.model_fields}
        for key in list(os.environ):
            if key.upper() in fields or key.upper().startswith("ELEVENLABS_"):
                mp.delenv(key)
        yield
