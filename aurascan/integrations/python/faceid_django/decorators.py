import time
from functools import wraps
from urllib.parse import urlencode

from django.shortcuts import redirect
from django.urls import reverse

from .conf import conf


def face_verified(view=None, minutes=None):
    """Require a live face scan of the SAME user within `minutes` (step-up for sensitive views)."""
    def deco(fn):
        @wraps(fn)
        def wrapper(request, *a, **kw):
            m = minutes or conf("STEP_UP_MINUTES")
            at = request.session.get("faceid_face_at", 0)
            same = not request.user.is_authenticated or request.session.get("faceid_face_user") == request.user.pk
            if at and at > time.time() - m * 60 and same:
                return fn(request, *a, **kw)
            return redirect(reverse("faceid:redirect") + "?" + urlencode({"step_up": "1", "next": request.get_full_path()}))
        return wrapper
    return deco(view) if view else deco
