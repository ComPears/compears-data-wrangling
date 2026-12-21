"""Collect current public edeka listings."""
import json
import sys
from pathlib import Path

SHARED = Path(__file__).resolve().parents[1] / "_shared"
if str(SHARED) not in sys.path:
    sys.path.insert(0, str(SHARED))

from public_catalog import fetch  # noqa: E402


def main():
    products = fetch("edeka")
    Path(__file__).with_name("edeka.json").write_text(json.dumps(products, ensure_ascii=False), encoding="utf-8")
    print(f"Collected {len(products)} public prices")


if __name__ == "__main__":
    main()
