# pip install flask   (faceid.py sits next to this file or on PYTHONPATH)
import os

from flask import Flask, jsonify, redirect, request, session, url_for

from faceid import FaceId, FaceIdError

app = Flask(__name__)
app.secret_key = os.environ["FLASK_SECRET"]
faceid = FaceId(os.environ["FACEID_URL"], secret_key=os.environ["FACEID_SECRET_KEY"],
                client_id=os.environ["FACEID_CLIENT_ID"], client_secret=os.environ["FACEID_CLIENT_SECRET"])


def find_user(claims):  # CHANGE THIS to query your database
    return USERS.get(claims.get("external_id")) or next((u for u in USERS.values() if u["email"] == claims.get("email")), None)


@app.get("/auth/faceid/redirect")
def faceid_redirect():
    a = faceid.authorization_url(url_for("faceid_callback", _external=True))
    session["faceid"] = {k: a[k] for k in ("state", "nonce", "code_verifier")}
    return redirect(a["url"])


@app.get("/auth/faceid/callback")
def faceid_callback():
    saved = session.pop("faceid", {})
    if request.args.get("error") or saved.get("state") != request.args.get("state"):
        return redirect("/login?error=Sign-in+failed")
    try:
        claims = faceid.exchange_code(request.args["code"], url_for("faceid_callback", _external=True),
                                      saved["code_verifier"], saved["nonce"])["claims"]
    except FaceIdError:
        return redirect("/login?error=Sign-in+failed")
    user = find_user(claims)
    if not user:
        return redirect("/login?error=No+linked+account")
    session["user_id"] = user["id"]
    return redirect("/dashboard")


@app.post("/auth/faceid/token")  # JS SDK button flow
def faceid_token():
    r = faceid.verify_token(request.json.get("token", ""))
    user = find_user(r["payload"]) if r.get("valid") else None
    if not user:
        return jsonify(message=r.get("reason", "No linked account")), 401
    session["user_id"] = user["id"]
    return jsonify(ok=True)
