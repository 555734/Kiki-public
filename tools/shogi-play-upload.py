#!/usr/bin/env python3
"""Upload one AI Shogi Kento bundle to Google Play's production track as a DRAFT.

The release is only a draft, so it is not reviewed until someone rolls it out in
Play Console. The edit is committed with changesNotSentForReview; if the app sends
changes for review automatically, Play refuses that flag, and the draft-only edit is
committed without it. Only non-secret store state is printed.
"""
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import base64
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

PACKAGE = "com.presentsoft.shogi3minutes"
API = "https://androidpublisher.googleapis.com/androidpublisher/v3/applications/" + PACKAGE
UPLOAD = "https://androidpublisher.googleapis.com/upload/androidpublisher/v3/applications/" + PACKAGE


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def token():
    account = json.loads(os.environ["PLAY_SERVICE_ACCOUNT_JSON"])
    now = int(time.time())
    head = b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claims = b64(json.dumps({"iss": account["client_email"], "iat": now, "exp": now + 1800,
        "aud": "https://oauth2.googleapis.com/token",
        "scope": "https://www.googleapis.com/auth/androidpublisher"}).encode())
    data = (head + "." + claims).encode()
    key = serialization.load_pem_private_key(account["private_key"].encode(), None)
    jwt = data.decode() + "." + b64(key.sign(data, padding.PKCS1v15(), hashes.SHA256()))
    form = urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": jwt}).encode()
    with urllib.request.urlopen(urllib.request.Request("https://oauth2.googleapis.com/token", data=form), timeout=60) as r:
        return json.load(r)["access_token"]


def call(url, bearer, method="GET", body=None, raw=None, ctype=None):
    headers = {"Authorization": "Bearer " + bearer}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if raw is not None:
        data = raw
        headers["Content-Type"] = ctype
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            out = r.read()
            return json.loads(out) if out else {}
    except urllib.error.HTTPError as err:
        detail = err.read().decode(errors="replace")[:600]
        sys.exit(f"Google Play API {method} {url.split(PACKAGE)[-1]} failed: HTTP {err.code} {detail}")


def main():
    aab = os.environ["AAB_PATH"]
    want_sha = os.environ["AAB_SHA256"].lower()
    version_code = int(os.environ["VERSION_CODE"])
    release_name = os.environ["RELEASE_NAME"]
    status = os.environ.get("RELEASE_STATUS", "draft")
    if status not in ("draft", "completed"):
        sys.exit("RELEASE_STATUS must be draft or completed")
    notes = open(os.environ["NOTES_PATH"], encoding="utf-8").read().strip()
    blob = open(aab, "rb").read()
    got_sha = hashlib.sha256(blob).hexdigest()
    if got_sha != want_sha:
        sys.exit(f"AAB SHA-256 mismatch: got {got_sha}")
    if len(notes) > 500:
        sys.exit("Release notes exceed 500 characters")
    print(f"AAB verified: {len(blob)} bytes, sha256 {got_sha}")

    bearer = token()
    edit = call(API + "/edits", bearer, "POST", {})["id"]
    committed = False
    try:
        tracks = call(API + f"/edits/{edit}/tracks", bearer).get("tracks", [])
        bundles = call(API + f"/edits/{edit}/bundles", bearer).get("bundles", [])
        codes = [int(b["versionCode"]) for b in bundles]
        if version_code in codes:
            print(f"Version code {version_code} is already uploaded; not uploading again")
        else:
            if codes and version_code <= max(codes):
                sys.exit(f"Version code {version_code} is not above the highest uploaded ({max(codes)})")
            up = call(UPLOAD + f"/edits/{edit}/bundles?uploadType=media", bearer, "POST",
                      raw=blob, ctype="application/octet-stream")
            if int(up["versionCode"]) != version_code:
                sys.exit(f"Uploaded bundle has version code {up['versionCode']}, expected {version_code}")
            print(f"Bundle uploaded: version code {up['versionCode']}")
        prod = next((t for t in tracks if t.get("track") == "production"), {"track": "production", "releases": []})
        for r in prod.get("releases", []):
            print(f"Production before: {r.get('name')} codes={r.get('versionCodes')} status={r.get('status')}")
        release = {"name": release_name, "versionCodes": [str(version_code)], "status": status,
                   "releaseNotes": [{"language": "ja-JP", "text": notes}]}
        if status == "completed":
            releases = [release]
        else:
            releases = [r for r in prod.get("releases", []) if r.get("status") != "draft"] + [release]
        call(API + f"/edits/{edit}/tracks/production", bearer, "PUT",
             {"track": "production", "releases": releases})
        if status == "completed":
            call(API + f"/edits/{edit}:commit", bearer, "POST", {})
            committed = True
            print(f"Committed: production release '{release_name}' ({version_code}) rolled out to 100%; Play sends it for review.")
            return
        try:
            call(API + f"/edits/{edit}:commit?changesNotSentForReview=true", bearer, "POST", {})
        except SystemExit as err:
            if "sent for review automatically" not in str(err):
                raise
            print("Retrying the draft-only commit without changesNotSentForReview.")
            call(API + f"/edits/{edit}:commit", bearer, "POST", {})
        committed = True
        print(f"Committed: production draft '{release_name}' with version code {version_code}. Draft only, not rolled out.")
    finally:
        if not committed:
            try:
                urllib.request.urlopen(urllib.request.Request(API + f"/edits/{edit}",
                    headers={"Authorization": "Bearer " + bearer}, method="DELETE"), timeout=60)
            except Exception:
                pass


if __name__ == "__main__":
    main()
