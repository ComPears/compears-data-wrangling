"""Sample public pages or validate German catalogs in temporary storage; never publish."""
import argparse
import json
from datetime import datetime, timezone
from tempfile import TemporaryDirectory
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "countries/de/_shared"), str(ROOT / "countries/nl/lidl")]
from scripts.finalize_store_catalog import finalize
from public_catalog import fetch
from de_product import structure_raw_products
from countries.nl.lidl.main import _product_from_grid
from countries.nl.lidl.structure import parse_entry
from product_sanitize import sanitize_entry_with_reason


class Grid(HTMLParser):
    def __init__(self):
        super().__init__()
        self.products = {}

    def handle_starttag(self, tag, attrs):
        payload = dict(attrs).get("data-grid-data")
        if payload:
            row = _product_from_grid(json.loads(payload), "Other")
            if row:
                self.products[row["raw_text"]] = parse_entry(row)


def sample(store):
    if store == "lidl":
        grid = Grid()
        request = Request("https://www.lidl.nl/c/eten-en-drinken/s10068374",
                          headers={"User-Agent": "Compears/1.0 (+https://compears.shop)"})
        with urlopen(request, timeout=20) as response:
            grid.feed(response.read(10_000_000).decode("utf-8"))
        return list(grid.products.values())
    return structure_raw_products(fetch(store, limit=1))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--full-de", choices=("edeka", "penny"), help="Run the real publication gates on a temporary catalog")
    args = cli.parse_args()
    if args.full_de:
        store = args.full_de
        started = datetime.now(timezone.utc).isoformat()
        with TemporaryDirectory() as work:
            catalog = Path(work) / f"{store}_structured.json"
            previous = ROOT / "countries" / "de" / store / catalog.name
            rows = structure_raw_products(fetch(store))
            catalog.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
            report = finalize("de", store, catalog, previous, started, Path(work) / "report.json")
            print(report["quality"])
        raise SystemExit(0)

    for store in ("edeka", "penny", "lidl"):
        rows = sample(store)
        country = "nl" if store == "lidl" else "de"
        clean = [sanitize_entry_with_reason(row, country=country, store=store)[0] for row in rows]
        sized = sum(bool(row and row.get("quantity")) for row in clean)
        print(f"{country}/{store}: {len(rows)} rows; {sum(map(bool, clean))} accepted; {sized} sized")
        if not sized:
            raise SystemExit(f"No usable packs for {store}")
