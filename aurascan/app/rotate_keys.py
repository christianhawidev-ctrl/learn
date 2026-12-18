"""Replace AuraScan's secret keys (use if the data folder was ever shared or made public).

    python -m app.rotate_keys

* New login-token secret: everyone (admins and app users) must sign in again.
* New single-sign-on (OIDC) signing key: apps using "Sign in with AuraScan" keep working,
  because they fetch the new public key automatically.
People, faces, attendance, settings and API keys are NOT changed.
"""
import os
import secrets
import sqlite3
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("AURASCAN_DATA") or (BASE / "data")).resolve()


def main():
    db = DATA / "facerec.db"
    if not db.exists():
        print("No database found in", DATA)
        return
    c = sqlite3.connect(db)
    c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('secret',?)", (secrets.token_hex(32),))
    c.commit()
    c.close()
    k = DATA / "oidc_key.json"
    if k.exists():
        k.unlink()
    print("Done. New secret keys are in place.")
    print(" - Everyone must sign in again.")
    print(" - Single sign-on key is replaced automatically when AuraScan starts.")
    print("Also: change the admin password, and in Developers - API create new secret (sk_) keys")
    print("and delete the old ones if other systems use them.")


if __name__ == "__main__":
    main()
