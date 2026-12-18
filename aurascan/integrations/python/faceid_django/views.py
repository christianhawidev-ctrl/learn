import json
import time

from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .conf import FaceIdError, client, conf


def find_user(claims):
    User = get_user_model()
    for claim, field in conf("MATCH"):
        val = claims.get(claim)
        if not val:
            continue
        try:
            u = User.objects.filter(**{field: val}).first()
        except (ValueError, TypeError):
            continue
        if u:
            return u
    return None


def _mark_face(request, user):
    request.session["faceid_face_at"] = int(time.time())
    request.session["faceid_face_user"] = user.pk


def _fail(request, msg):
    messages.error(request, msg)
    return redirect(conf("LOGIN_FAILED_REDIRECT"))


@require_GET
def redirect_to_faceid(request):
    step_up = request.GET.get("step_up") == "1"
    extra = {"acr_values": "face"} if step_up else {}
    a = client().authorization_url(request.build_absolute_uri(reverse("faceid:callback")), **extra)
    request.session["faceid_oidc"] = {"state": a["state"], "nonce": a["nonce"], "verifier": a["code_verifier"],
                                      "step_up": step_up, "next": request.GET.get("next", "")}
    return redirect(a["url"])


@require_GET
def callback(request):
    saved = request.session.pop("faceid_oidc", {})
    if request.GET.get("error"):
        return _fail(request, "Sign-in was cancelled." if request.GET["error"] == "access_denied" else "AuraScan sign-in failed.")
    if not saved.get("state") or saved["state"] != request.GET.get("state"):
        return _fail(request, "Your sign-in session expired. Please try again.")
    try:
        claims = client().exchange_code(request.GET.get("code", ""), request.build_absolute_uri(reverse("faceid:callback")),
                                        saved["verifier"], saved["nonce"])["claims"]
    except FaceIdError:
        return _fail(request, "Could not complete AuraScan sign-in.")
    user = find_user(claims)
    if saved.get("step_up"):
        if "face" not in claims.get("amr", []):
            return _fail(request, "A live face scan is required for this action.")
        if not user or (request.user.is_authenticated and user.pk != request.user.pk):
            return _fail(request, "The face scanned does not belong to the signed-in account.")
        _mark_face(request, user)
        return redirect(saved.get("next") or conf("LOGIN_REDIRECT"))
    if not user:
        return _fail(request, "Your face was recognised, but no account here is linked to it.")
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    if "face" in claims.get("amr", []):
        _mark_face(request, user)
    return redirect(saved.get("next") or conf("LOGIN_REDIRECT"))


@require_POST
def sdk_token(request):
    token = json.loads(request.body or b"{}").get("token", "")
    try:
        r = client().verify_token(token)
    except FaceIdError as e:
        return JsonResponse({"message": str(e)}, status=502)
    if not r.get("valid"):
        return JsonResponse({"message": r.get("reason", "Invalid sign-in")}, status=401)
    p = r["payload"]
    claims = {**p, "preferred_username": p.get("username")}
    user = find_user(claims)
    if not user:
        return JsonResponse({"message": "No account here is linked to this face."}, status=403)
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    if "face" in p.get("method", ""):
        _mark_face(request, user)
    return JsonResponse({"ok": True, "redirect": conf("LOGIN_REDIRECT")})


@require_http_methods(["POST", "DELETE"])
def link(request):
    """POST {challenge_id}: enable face sign-in for the signed-in user. DELETE: turn it off and erase face data."""
    if not request.user.is_authenticated:
        return JsonResponse({"message": "Sign in first"}, status=401)
    u, fid = request.user, client()
    ext = str(getattr(u, conf("EXTERNAL_ID_FIELD")))
    if request.method == "DELETE":
        p = fid.lookup(ext)
        if p:
            fid.delete_person(p["id"])
        return JsonResponse({"ok": True, "message": "Face sign-in turned off and face data deleted."})
    challenge = json.loads(request.body or b"{}").get("challenge_id", "")
    try:
        fid.link_face(challenge, name=u.get_full_name() or u.get_username(), email=getattr(u, "email", "") or "", external_id=ext)
    except FaceIdError as e:
        return JsonResponse({"message": str(e)}, status=e.status if 400 <= e.status < 500 else 502)
    return JsonResponse({"ok": True, "message": "Face sign-in is now enabled."})
