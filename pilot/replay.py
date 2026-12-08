"""Verify determinism of the fixed, privacy-preserving pilot input."""

import hashlib

from pilot.report import CACHE, run


def verify():
    def signature():
        run()
        return [
            hashlib.sha256((CACHE / file).read_bytes()).hexdigest()
            for file in ["report.json", "preview.html"]
        ]

    baseline = signature()
    assert baseline == signature() == signature()
    print("Identical report and preview after two replays:", *baseline)


if __name__ == "__main__":
    verify()
