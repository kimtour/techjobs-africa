"""Read the authenticated Apify billing limits without starting an Actor."""

import json
import os
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def get(path, token):
    request = Request(
        "https://api.apify.com/v2/" + path,
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with urlopen(request, timeout=20) as response:
            return json.load(response)["data"]
    except HTTPError as error:
        raise RuntimeError(f"Apify account check returned HTTP {error.code}") from None


def preflight(token):
    account = get("users/me", token)
    limits = get("users/me/limits", token)
    return {
        "plan": account.get("plan"),
        "account_is_org": account.get("isOrganization"),
        "monthly_max": limits.get("limits", {}).get("maxMonthlyUsageUsd"),
        "monthly_used": limits.get("current", {}).get("monthlyUsageUsd"),
        "cycle": limits.get("cycle"),
    }


if __name__ == "__main__":
    token = os.environ.get("APIFY_TOKEN", "").strip()
    if not token:
        raise SystemExit("APIFY_TOKEN is absent. No Actors were started.")
    print(json.dumps(preflight(token)))
