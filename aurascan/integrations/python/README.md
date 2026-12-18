# AuraScan for Python

## Any Python app (Flask, FastAPI, scripts): `faceid.py`
One file, standard library only (Python 3.8+).
```python
from faceid import FaceId
faceid = FaceId("https://faceid.myorg.ac.ke", secret_key=..., client_id=..., client_secret=...)

a = faceid.authorization_url("https://app/callback")      # save a["state"], a["nonce"], a["code_verifier"] in the session
claims = faceid.exchange_code(code, "https://app/callback", code_verifier=..., nonce=...)   # verified ID token claims
faceid.verify_token(token)            # token from the faceauth.js face button
faceid.lookup("EMP-0042")             # None when not found
faceid.search_image("photo.jpg", reason="Visitor check")
```
Flask example: `examples/flask_app.py`.

## Django: `faceid_django`
Copy `faceid.py` and `faceid_django/` next to your project's apps.
```python
INSTALLED_APPS += ["faceid_django"]
FACEID = {
    "URL": "https://faceid.myorg.ac.ke",
    "SECRET_KEY": os.environ["FACEID_SECRET_KEY"], "PUBLIC_KEY": os.environ.get("FACEID_PUBLIC_KEY"),
    "CLIENT_ID": os.environ["FACEID_CLIENT_ID"], "CLIENT_SECRET": os.environ["FACEID_CLIENT_SECRET"],
    "MATCH": [("external_id", "pk"), ("email", "email")],     # how to find your User
    "LOGIN_REDIRECT": "/dashboard/",
}
# urls.py
path("auth/faceid/", include("faceid_django.urls")),       # redirect URL: https://YOUR-APP/auth/faceid/callback/
```
```django
{% load faceid %}{% faceid_button %}
```
```python
from faceid_django.decorators import face_verified
@login_required
@face_verified(minutes=5)          # needs a fresh live face scan, not just a password
def approve_payroll(request): ...
```
