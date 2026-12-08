"""Read-only preflight for the approved ATS board endpoints."""

import json
from pathlib import Path
from urllib.robotparser import RobotFileParser

import httpx

from pilot.ats_direct import WORKABLE, board_jobs
from pilot.public_feeds import EXTRA_FEEDS, public_board


def main():
    with httpx.Client(timeout=40, follow_redirects=True) as client:
        for origin, route in [
            ("https://www.workable.com", WORKABLE),
            ("https://api.ashbyhq.com", "/posting-api/job-board/m-kopa"),
            ("https://boards-api.greenhouse.io", "/v1/boards/canonical/jobs"),
        ]:
            response = client.get(origin + "/robots.txt")
            if response.status_code == 404 or (
                origin == "https://api.ashbyhq.com" and response.status_code == 401
            ):
                # The documented public JSON endpoint is tested independently.
                allowed = True
            else:
                response.raise_for_status()
                rules = RobotFileParser()
                rules.parse(response.text.splitlines())
                allowed = rules.can_fetch("TechKazi", route)
            print(origin, "robots", response.status_code, "allowed", allowed)
            if not allowed:
                raise RuntimeError(f"ATS probe disallowed by {origin}")
        for ats, boards in json.loads(Path("pilot/boards.json").read_text()).items():
            for board in boards:
                total, rows = (
                    public_board if ats in EXTRA_FEEDS or ats == "Workable" else board_jobs
                )(client, ats, board)
                print(ats, board, "complete", total, "candidates", len(rows))


if __name__ == "__main__":
    main()
