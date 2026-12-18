#!/usr/bin/env python3
"""One-time OAuth setup for the shop's own Google account.

Prints a consent URL (scopes: spreadsheets + drive.file, offline access),
reads the authorization code you paste back, exchanges it for a refresh
token and prints the .env lines to add. Nothing is written unless
--write-env is given, and then only into a .env file that is gitignored.

Create the OAuth client first: Google Cloud Console -> APIs & Services ->
Credentials -> Create credentials -> OAuth client ID -> Desktop app.
Pass its client id/secret via --client-id/--client-secret or the
GOOGLE_OAUTH_CLIENT_ID / GOOGLE_OAUTH_CLIENT_SECRET environment variables.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPES = "https://www.googleapis.com/auth/spreadsheets https://www.googleapis.com/auth/drive.file"
# Desktop-app clients accept loopback redirects; the browser lands on a
# localhost page that fails to load, and the code is in the address bar.
REDIRECT_URI = "http://localhost"


def build_consent_url(client_id: str) -> str:
    query = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": REDIRECT_URI,
            "response_type": "code",
            "scope": SCOPES,
            "access_type": "offline",
            "prompt": "consent",
        }
    )
    return f"{AUTH_URL}?{query}"


def extract_code(raw: str) -> str:
    """Accept either the bare code or the full redirect URL pasted back."""
    raw = raw.strip()
    if "code=" in raw:
        parsed = urllib.parse.urlparse(raw)
        codes = urllib.parse.parse_qs(parsed.query).get("code") or []
        if codes:
            return codes[0]
    return raw


def exchange_code(client_id: str, client_secret: str, code: str, opener=None) -> dict:
    body = urllib.parse.urlencode(
        {
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": REDIRECT_URI,
            "grant_type": "authorization_code",
        }
    ).encode()
    request = urllib.request.Request(
        TOKEN_URL,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    open_url = opener or urllib.request.urlopen
    try:
        with open_url(request) as response:
            return json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", "replace")[:300]
        raise SystemExit(f"Token exchange failed (HTTP {err.code}): {detail}") from err


def env_lines(client_id: str, client_secret: str, refresh_token: str) -> dict[str, str]:
    return {
        "GOOGLE_OAUTH_CLIENT_ID": client_id,
        "GOOGLE_OAUTH_CLIENT_SECRET": client_secret,
        "GOOGLE_OAUTH_REFRESH_TOKEN": refresh_token,
    }


def update_env_text(text: str, values: dict[str, str]) -> str:
    lines, seen = [], set()
    for line in text.splitlines():
        key = line.split("=", 1)[0].strip() if "=" in line else ""
        if key in values:
            lines.append(f"{key}={values[key]}")
            seen.add(key)
        else:
            lines.append(line)
    for key, value in values.items():
        if key not in seen:
            lines.append(f"{key}={value}")
    return "\n".join(lines) + "\n"


def env_file_is_gitignored(env_path: Path) -> bool:
    for directory in [env_path.resolve().parent, *env_path.resolve().parents]:
        gitignore = directory / ".gitignore"
        if gitignore.is_file():
            entries = {
                line.strip()
                for line in gitignore.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.strip().startswith("#")
            }
            if ".env" in entries or ".env.*" in entries:
                return True
            return False
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-id", default=os.environ.get("GOOGLE_OAUTH_CLIENT_ID", ""))
    parser.add_argument(
        "--client-secret", default=os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET", "")
    )
    parser.add_argument(
        "--write-env",
        action="store_true",
        help="write the three GOOGLE_OAUTH_* lines into --env-file (must be gitignored)",
    )
    parser.add_argument("--env-file", default=".env")
    args = parser.parse_args()

    if not args.client_id or not args.client_secret:
        print(
            "Missing OAuth client id/secret. Create a Desktop OAuth client in "
            "Google Cloud Console, then pass --client-id/--client-secret or set "
            "GOOGLE_OAUTH_CLIENT_ID/GOOGLE_OAUTH_CLIENT_SECRET.",
            file=sys.stderr,
        )
        return 1

    print("1. Open this URL, sign in with the shop's Google account and allow access:")
    print(build_consent_url(args.client_id))
    print(
        "2. The browser redirects to a localhost page that will not load; "
        "copy the full address (or just the code= value) and paste it here."
    )
    code = extract_code(input("Authorization code: "))
    if not code:
        print("No authorization code given.", file=sys.stderr)
        return 1

    payload = exchange_code(args.client_id, args.client_secret, code)
    refresh_token = payload.get("refresh_token") or ""
    if not refresh_token:
        print(
            "Google returned no refresh_token. Re-run and make sure the consent "
            "screen was shown (prompt=consent); a previously granted consent "
            "without it returns only an access token.",
            file=sys.stderr,
        )
        return 1

    values = env_lines(args.client_id, args.client_secret, refresh_token)
    if args.write_env:
        env_path = Path(args.env_file)
        if not env_file_is_gitignored(env_path):
            print(
                f"Refusing to write secrets: {env_path} is not covered by a "
                ".gitignore .env entry.",
                file=sys.stderr,
            )
            return 1
        existing = env_path.read_text(encoding="utf-8") if env_path.is_file() else ""
        env_path.write_text(update_env_text(existing, values), encoding="utf-8")
        env_path.chmod(0o600)
        print(f"Wrote GOOGLE_OAUTH_* into {env_path} (mode 600). Restart the bot.")
    else:
        print("Add these lines to your .env (keep them secret, never commit):")
        for key, value in values.items():
            print(f"{key}={value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
