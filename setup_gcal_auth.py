"""
One-time Google Calendar OAuth2 setup.
Run this locally to generate a refresh token, then store it as a GitHub secret.

Prerequisites:
1. Go to https://console.cloud.google.com/
2. Create a project (or use existing)
3. Enable the Google Calendar API
4. Create OAuth 2.0 credentials (Desktop app type)
5. Download the credentials JSON file

Usage:
    python setup_gcal_auth.py --credentials ~/Downloads/client_secret.json

After running, copy the token for GitHub:
    cat ~/.config/health-insights/gcal_token.json | pbcopy
    # Paste as GCAL_TOKEN_JSON in repo Settings > Secrets > Actions
"""

import argparse
import json
import os
import sys

TOKEN_FILE = os.path.expanduser("~/.config/health-insights/gcal_token.json")
SCOPES     = ["https://www.googleapis.com/auth/calendar.readonly"]


def main():
    parser = argparse.ArgumentParser(description="Set up Google Calendar OAuth token")
    parser.add_argument("--credentials", required=True,
                        help="Path to OAuth2 credentials JSON downloaded from Google Cloud Console")
    args = parser.parse_args()

    creds_path = os.path.expanduser(args.credentials)
    if not os.path.exists(creds_path):
        print(f"ERROR: credentials file not found at {creds_path}")
        sys.exit(1)

    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError:
        print("ERROR: google-auth-oauthlib not installed. Run: pip install google-auth-oauthlib")
        sys.exit(1)

    print("Google Calendar OAuth Setup")
    print("=" * 40)
    print("A browser window will open. Sign in and grant read-only calendar access.\n")

    flow = InstalledAppFlow.from_client_secrets_file(creds_path, SCOPES)
    creds = flow.run_local_server(port=0)

    os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
    with open(TOKEN_FILE, "w") as f:
        f.write(creds.to_json())

    print(f"\n✓ Token saved to {TOKEN_FILE}")

    with open(TOKEN_FILE) as f:
        token_json = f.read()

    print("\n" + "=" * 60)
    print("GitHub Secret — copy the value below:")
    print("Secret name: GCAL_TOKEN_JSON")
    print("=" * 60)
    print(token_json)
    print("=" * 60)
    print("\nOr run: cat ~/.config/health-insights/gcal_token.json | pbcopy")


if __name__ == "__main__":
    main()
