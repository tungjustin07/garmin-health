"""
One-time Garmin authentication setup.

Uses the widget+cffi login strategy (PR #345) which bypasses SSO 429 rate
limiting by using an HTML form flow with no clientId parameter.

Usage:
    python3 setup_garmin_auth.py

Requires GARMIN_EMAIL and GARMIN_PASSWORD in .env.
Saves tokens to ~/.garmin_tokens/ (set GARMIN_TOKENSTORE to override).

After running, copy tokens as a GitHub secret:
    cat ~/.garmin_tokens/garmin_tokens.json | pbcopy
    → paste as GARMIN_TOKEN_JSON in GitHub repo Settings → Secrets → Actions
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

TOKENSTORE = os.path.expanduser(os.getenv("GARMIN_TOKENSTORE", "~/.garmin_tokens"))


def main():
    email    = os.getenv("GARMIN_EMAIL")
    password = os.getenv("GARMIN_PASSWORD")

    if not email or not password:
        print("ERROR: Set GARMIN_EMAIL and GARMIN_PASSWORD in .env first.")
        sys.exit(1)

    try:
        from garminconnect import Garmin
        import garth
    except ImportError:
        print("ERROR: run:  pip3 install -r requirements.txt")
        sys.exit(1)

    # Route to consumer SSO domain — less aggressively rate-limited than the
    # default sso.garmin.com/mobile/api endpoint. Per past project learnings.
    garth.configure(domain="garmin.com")

    try:
        import curl_cffi  # noqa: F401
    except ImportError:
        print("ERROR: curl_cffi not installed. run:  pip3 install curl_cffi")
        sys.exit(1)

    print(f"Logging in as {email} (using widget+cffi strategy)...")
    # Wipe any stale tokens — passing tokenstore= to login() restores from disk,
    # so dead tokens 401 before the password flow ever runs.
    token_file = Path(TOKENSTORE) / "garmin_tokens.json"
    cookie_file = Path(TOKENSTORE) / "garmin_cookies.json"
    for f in (token_file, cookie_file):
        if f.exists():
            f.unlink()
            print(f"  removed stale {f.name}")

    client = Garmin(
        email=email,
        password=password,
        prompt_mfa=lambda: input("Enter Garmin MFA code: ").strip(),
    )
    Path(TOKENSTORE).mkdir(parents=True, exist_ok=True)
    client.login(tokenstore=TOKENSTORE)

    print(f"\nSuccess! Logged in as: {client.display_name}")
    print(f"Tokens saved to: {token_file}")
    print("\nTo add as GitHub secret GARMIN_TOKEN_JSON:")
    print(f"  cat {token_file} | pbcopy")


if __name__ == "__main__":
    main()
