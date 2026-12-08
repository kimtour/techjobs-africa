"""One background pilot refresh. No production entry point or scheduler."""

import json

import httpx

from pilot.ats_direct import CACHE, board_jobs, refresh, save, workable
from pilot.discover import discover
from pilot.report import run


def main():
    CACHE.mkdir(exist_ok=True)
    manifest = json.loads(open("pilot/boards.json").read())
    boards = {(ats, b.casefold()): b for ats, group in manifest.items() for b in group}
    registry = CACHE / "boards.json"
    if registry.exists():
        for ats, board in json.loads(registry.read_text()):
            boards.setdefault((ats, board.casefold()), board)
    for ats, board in discover():
        boards.setdefault((ats, board.casefold()), board)
    verified = set()
    with httpx.Client(timeout=120, follow_redirects=True) as client:
        for (ats, _), board in sorted(boards.items()):
            state = refresh(ats, board, lambda: board_jobs(client, ats, board))
            if "count" in state:
                verified.add((ats, board))
        refresh("Workable", "global", lambda: workable(client))
    save(registry, sorted(verified))
    discover()
    run()


if __name__ == "__main__":
    main()
