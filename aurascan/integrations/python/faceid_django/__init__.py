"""
Sign in with AuraScan for Django.

settings.py
    INSTALLED_APPS += ["faceid_django"]
    FACEID = {
        "URL": "https://faceid.myorg.ac.ke",
        "SECRET_KEY": os.environ["FACEID_SECRET_KEY"],
        "PUBLIC_KEY": os.environ.get("FACEID_PUBLIC_KEY"),
        "CLIENT_ID": os.environ["FACEID_CLIENT_ID"],
        "CLIENT_SECRET": os.environ["FACEID_CLIENT_SECRET"],
        # How to find the Django user: (AuraScan claim, User field), first match wins
        "MATCH": [("external_id", "pk"), ("email", "email"), ("preferred_username", "username")],
        "LOGIN_REDIRECT": "/",
        "LOGIN_FAILED_REDIRECT": "/accounts/login/",
        "STEP_UP_MINUTES": 10,
    }
urls.py
    path("auth/faceid/", include("faceid_django.urls")),
template
    {% load faceid %} {% faceid_button %}
views needing a fresh face scan
    from faceid_django.decorators import face_verified
    @login_required
    @face_verified(minutes=5)
    def approve_payroll(request): ...
"""
