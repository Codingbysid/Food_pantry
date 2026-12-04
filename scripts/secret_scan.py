"""Fail CI when tracked files contain obvious credentials. Prints locations only."""
from __future__ import annotations

import re
import subprocess
import sys

PATTERNS = (
    re.compile(r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----"),
    re.compile(r"\bsk_live_[0-9a-zA-Z]{8,}"),
    re.compile(r"\bsb_secret_[0-9a-zA-Z]{8,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
)

SKIP_PREFIXES = ("docs/",)


def tracked_files() -> list[str]:
    result = subprocess.run(["git", "ls-files"], check=True, capture_output=True, text=True)
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def main() -> int:
    findings: list[str] = []
    for path in tracked_files():
        if path.startswith(SKIP_PREFIXES) or path.endswith(".example"):
            continue
        try:
            text = open(path, "r", encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        for pattern in PATTERNS:
            if pattern.search(text):
                findings.append(f"{path}: matched {pattern.pattern}")
                break
    if findings:
        print("Secret scan found committed credential material:")
        print("\n".join(findings))
        return 1
    print("Secret scan found no committed private keys or service-role tokens.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
