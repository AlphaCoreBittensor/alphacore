#!/usr/bin/env python3
"""
Print AWS regions for a given service (best-effort).

Uses AWS CLI when available; falls back to the static list in helpers.

Usage:
  python scripts/utils/aws_regions.py [service]
"""

import json
import subprocess
import sys

from modules.generation.terraform.providers.aws import helpers


def _from_cli(service: str) -> list[str]:
    if service == "ec2":
        output = subprocess.check_output(
            ["aws", "ec2", "describe-regions", "--all-regions", "--output", "json"],
            text=True,
        )
        payload = json.loads(output)
        return [r["RegionName"] for r in payload.get("Regions", []) if r.get("RegionName")]
    return []


def main() -> int:
    service = sys.argv[1] if len(sys.argv) > 1 else "ec2"
    try:
        regions = _from_cli(service)
        if regions:
            print("
".join(sorted(set(regions))))
            return 0
    except Exception as exc:
        print(f"Warning: AWS CLI lookup failed ({exc}). Falling back to static list.", file=sys.stderr)

    print("
".join(helpers.available_regions()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
