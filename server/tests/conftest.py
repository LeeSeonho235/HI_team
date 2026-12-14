import os

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from api.settings import ApiSettings
from core import models  # noqa: F401  (테이블 등록)
from core.config import Settings
from core.db import Base, make_session_factory

# 셸에 ENV=prod 가 있어도 테스트가 깨지지 않게, 테스트 파일을 불러오기 전에(이 파일이 먼저 불린다) 지운다.
# api/main.py 는 불러올 때 create_app() 을 돌리고(운영인데 로그인이 꺼져 있으면 시작 거절), 아래 isolated_settings 는 그보다 늦게 돈다.
# 위 import 들은 불러올 때 설정을 읽지 않는다
os.environ.pop("ENV", None)


@pytest.fixture
def session():
    engine = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with make_session_factory(engine)() as s:
        yield s


@pytest.fixture(scope="session", autouse=True)
def no_slide_images_by_default():
    """모듈·세션 단위 fixture(덱 하나를 미리 만들어 두는 것)도 원본 슬라이드 그림을 만들지 않게 세션 시작부터 끈다 (isolated_settings 보다 먼저 돈다)."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("SLIDE_IMAGES", "0")
        yield


@pytest.fixture(autouse=True)
def isolated_settings():
    """테스트는 저장소 루트 .env 와 셸의 설정 환경 변수를 읽지 않는다 (값을 붙여 실행해도 결과가 같게).

    Settings(...) 가 _env_file 을 주지 않으면 None 으로 만든다 (model_config 의 env_file 은 그대로, 직접 _env_file 을 준 테스트도 그대로).
    Settings·ApiSettings 필드 이름의 환경 변수(대소문자 무관)와 ELEVENLABS_* 는 지운다. 각 테스트의 monkeypatch.setenv 는 이 뒤라 그대로 동작한다.
    테스트의 monkeypatch 와 따로 두어, 테스트 중간의 monkeypatch.undo() 가 이 격리를 되돌리지 않게 한다.
    """
    init = Settings.__init__

    def no_dotenv(self, *args, **kwargs):
        kwargs.setdefault("_env_file", None)
        init(self, *args, **kwargs)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(Settings, "__init__", no_dotenv)
        fields = {name.upper() for name in (*Settings.model_fields, *ApiSettings.model_fields)}  # 웹 API 설정(WEB_ALLOW_REAL, USER_DAILY_* 등)도
        for key in list(os.environ):
            if key.upper() in fields or key.upper().startswith("ELEVENLABS_"):
                mp.delenv(key)
        # 원본 슬라이드 그림(LibreOffice 렌더)은 무겁고 공용 서버 부하가 커서 테스트에서는 기본으로 끈다.
        # 그림을 만드는 테스트는 monkeypatch.setenv("SLIDE_IMAGES", "1") 이나 import_pptx(slide_images=True) 로 켠다.
        mp.setenv("SLIDE_IMAGES", "0")
        yield


@pytest.fixture(autouse=True)
def no_web_real_auto_from_shell(monkeypatch):
    """셸이나 .env 에 WEB_REAL_AUTO 가 있어도 테스트는 꺼진 상태에서 시작한다 (켜는 테스트는 설정 인자로 직접 켠다)."""
    monkeypatch.delenv("WEB_REAL_AUTO", raising=False)


@pytest.fixture(autouse=True)
def rule_outline_unless_a_test_asks_for_claude(monkeypatch):
    """문서 목차는 실제 AI 모드(WEB_ALLOW_REAL + 관리자 토큰)에서 항상 Claude 로 만든다 (WEB_OUTLINE_AI=0 만 끈다).
    영상·PPT·음성 등 다른 것을 시험하는 실제 모드 테스트가 목차 때문에 Claude 를 부르지 않도록 기본으로 끈다.
    목차 AI 를 시험하는 테스트(test_api_outline_ai.py)는 설정 인자(web_outline_ai=...)로 직접 정한다 (인자가 환경 변수보다 우선)."""
    monkeypatch.setenv("WEB_OUTLINE_AI", "0")
