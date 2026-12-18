import sys
from pathlib import Path

from django.conf import settings

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # makes faceid.py importable when copied alongside
from faceid import FaceId, FaceIdError  # noqa: E402

DEFAULTS = {"URL": "", "SECRET_KEY": None, "PUBLIC_KEY": None, "CLIENT_ID": None, "CLIENT_SECRET": None,
            "SCOPES": "openid profile email", "MATCH": [("external_id", "pk"), ("email", "email")],
            "LOGIN_REDIRECT": "/", "LOGIN_FAILED_REDIRECT": "/accounts/login/", "STEP_UP_MINUTES": 10,
            "EXTERNAL_ID_FIELD": "pk"}


def conf(key):
    return {**DEFAULTS, **getattr(settings, "FACEID", {})}[key]


def client() -> FaceId:
    return FaceId(conf("URL"), secret_key=conf("SECRET_KEY"), client_id=conf("CLIENT_ID"),
                  client_secret=conf("CLIENT_SECRET"), scopes=conf("SCOPES"))


__all__ = ["conf", "client", "FaceIdError"]
