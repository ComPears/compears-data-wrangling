"""Read the public shelf-price markup without loading trackers or using private APIs."""
from __future__ import annotations

import json
import os
import re
import ssl
import time
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from http.client import HTTPSConnection, IncompleteRead, RemoteDisconnected
from urllib.parse import quote, urljoin, urlsplit
from zoneinfo import ZoneInfo

import certifi
from de_product import raw_product
from countries.de._shared.seed_queries import SEED_QUERIES
from structured_metadata import extract_products

BERLIN = ZoneInfo("Europe/Berlin")


class TransientFailure(RuntimeError):
    """Retry temporary gateway problems, never authentication or rate limits."""


def _page(store: str, query: str = "") -> str:
    host, path = {
        "edeka": ("edeka24.de", "/index.php?cl=search&searchparam=" + quote(query, safe="")),
        "penny": ("www.penny.de", "/angebote"),
    }[store]
    conn = HTTPSConnection(host, timeout=20, context=ssl.create_default_context(cafile=certifi.where()))
    try:
        conn.request("GET", path, headers={"User-Agent": "Compears/1.0 (+https://compears.shop)"})
        response = conn.getresponse()
        if response.status in {500, 502, 503, 504}:
            raise TransientFailure(f"HTTP {response.status}")
        if response.status != 200:
            raise RuntimeError(f"{store}: HTTP {response.status}; stopping collection")
        body = response.read(10_000_001)
        if len(body) > 10_000_000:
            raise ValueError(f"{store}: oversized response")
        return body.decode("utf-8")
    finally:
        conn.close()


class EdekaCards(HTMLParser):
    def __init__(self):
        super().__init__()
        self.depth = self.price_depth = 0
        self.rows = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        classes = (values.get("class") or "").split()
        if tag == "div":
            if self.depth:
                self.depth += 1
                if "price" in classes:
                    self.price_depth = self.depth
            elif "product-item" in classes:
                self.depth = 1
                self.name = self.link = self.price = self.image = ""
                self.buy = False
        if not self.depth:
            return
        if tag == "a" and "title" in classes:
            self.link = values.get("href") or ""
            self.name = values.get("title") or ""
        if tag == "img" and not self.image:
            self.image = values.get("src") or ""
        if tag == "a" and values.get("title") == "In den Warenkorb" and "disabled" not in classes:
            self.buy = True

    def handle_data(self, data):
        if self.price_depth:
            self.price += data

    def handle_endtag(self, tag):
        if tag != "div" or not self.depth:
            return
        if self.price_depth == self.depth:
            self.price_depth = 0
        self.depth -= 1
        if self.depth or not self.buy or not re.fullmatch(r"\s*\d+,\d\d\s*€\s*", self.price):
            return
        url = urlsplit(urljoin("https://edeka24.de", self.link))
        if url.scheme != "https" or url.netloc != "edeka24.de" or not url.path.endswith(".html"):
            return
        product = raw_product(name=self.name, price=self.price, image=self.image,
                              url="https://edeka24.de" + url.path, availability="InStock")
        if product:
            self.rows.append(dict(product, sourceMethod="edeka24_public_card"))


class PennyOffers(HTMLParser):
    def __init__(self, now=None):
        super().__init__()
        self.today = (now or datetime.now(BERLIN)).astimezone(BERLIN).date()
        self.active = False
        self.rows = []

    def handle_starttag(self, tag, attrs):
        self.active = tag == "script" and dict(attrs).get("type") == "application/ld+json"

    def handle_endtag(self, tag):
        self.active = False

    def handle_data(self, data):
        if not self.active or len(data) > 2_000_000:
            return
        try:
            document = json.loads(data)
        except (ValueError, RecursionError):
            return
        if not isinstance(document, dict):
            return
        for group in document.get("@graph") or [document]:
            if not isinstance(group, dict) or group.get("@type") != "OfferCatalog":
                continue
            for listing in group.get("itemListElement") or []:
                if isinstance(listing, dict) and isinstance(listing.get("item"), dict):
                    self.collect(listing["item"])

    def collect(self, item):
        offer = item.get("offers")
        if not isinstance(offer, dict) or offer.get("description") or offer.get("@type") != "Offer":
            return
        try:
            start = date.fromisoformat(str(offer.get("validFrom")))
            end = min(date.fromisoformat(str(offer[key])) for key in ("validThrough", "priceValidUntil") if offer.get(key))
        except ValueError:
            return
        if not start <= self.today <= end:
            return
        # German thousands separators; do not infer a pack from the reference €/kg price.
        description = str(item.get("description") or "").split("(")[0].strip()
        description = re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", description)
        match = re.fullmatch(r"(?:je\s+)?(\d+(?:,\d+)?)[ -]*(kg|g|ml|l|Stück)(?:-[A-Za-zäöüß]+)?", description, re.I)
        if not match:
            return
        size = match[1] + " " + ("Stück" if match[2].lower() == "stück" else match[2])
        # Align the date-only checks in the shared extractor with the local calendar day.
        now = datetime.combine(self.today, datetime.min.time(), BERLIN).replace(hour=12)
        for product in extract_products(item, base_url="https://www.penny.de", currency="EUR", now=now):
            if not product["url"].startswith("https://www.penny.de/angebote/"):
                continue
            row = raw_product(**{k: product[k] for k in ("name", "price", "url", "image", "availability")},
                              size=size, offer=f"Angebot bis {end.isoformat()}")
            if row and row["s"]:
                expires = datetime.combine(end + timedelta(days=1), datetime.min.time(), BERLIN)
                self.rows.append(dict(row, sourceMethod="penny_jsonld", priceExpiresAt=expires.isoformat()))


def read_page(store, query):
    for attempt in range(3):
        try:
            return _page(store, query)
        except (TransientFailure, TimeoutError, ConnectionError, IncompleteRead, RemoteDisconnected) as exc:
            if attempt == 2:
                raise TransientFailure(f"{store}: exhausted temporary retries") from exc
            time.sleep(2 ** (attempt + 1))


def fetch(store, limit=None):
    queries = SEED_QUERIES[:limit or int(os.getenv("DE_MAX_QUERIES", "80"))] if store == "edeka" else [""]
    products = {}
    previous_failed = False
    for index, query in enumerate(queries):
        if index:
            time.sleep(1)
        parser = EdekaCards() if store == "edeka" else PennyOffers()
        try:
            parser.feed(read_page(store, query))
        except TransientFailure:
            # Finalization still checks minimum, coverage and drift against the
            # last good catalog. Abort consecutive outages even if it is large.
            if index == 0 or previous_failed or store != "edeka":
                raise
            print(f"::warning::{store} skipped unavailable search {index + 1}")
            previous_failed = True
            continue
        previous_failed = False
        parser.close()
        for row in parser.rows:
            products[row["i"]] = row
        if index >= 4 and not products:
            break
    if not products:
        raise RuntimeError(f"{store}: no public prices found")
    return list(products.values())
