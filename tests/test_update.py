"""Update check logic (no network). Run with: python tests/test_update.py"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apoeditor import update

FAILURES = []


def check(label, condition, detail=""):
    if not condition:
        FAILURES.append(label)
    status = "PASS" if condition else "FAIL"
    print(f"{status}  {label}" + (f"   {detail}" if detail else ""))


def main():
    check("parses tags", update.parse_version("v2.10.1") == (2, 10, 1))
    check("ignores pre-release suffixes", update.parse_version("v3.0.0-beta.2") == (3, 0, 0))
    check("newer minor is newer", update.is_newer("v2.1.0", "2.0.0"))
    check("same version is not newer", not update.is_newer("v2.0.0", "2.0.0"))
    check("10 sorts after 9", update.is_newer("v2.10.0", "2.9.0"))
    check("garbage is never newer", not update.is_newer("latest", "2.0.0"))
    check("due after a day", update.due(0.0, update.INTERVAL))
    check("not due within a day", not update.due(1000.0, 1000.0 + update.INTERVAL - 1))
    print("\nALL PASS" if not FAILURES else f"\n{len(FAILURES)} FAILED: {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
