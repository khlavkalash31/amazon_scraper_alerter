#!/usr/bin/env python3
"""Check Amazon product prices and send a Gmail alert when one drops.

Products are listed in products.json next to this script. Each one alerts when
its price is at or below "threshold", or when it is at least "min_discount_pct"
percent below its reference price: the struck-through list price Amazon shows,
or, when there is none, the first price this script recorded for it (kept in
price_state.json).

Meant to be run at login via run_price_alert.sh. Gmail credentials are read from
environment variables, or from a .env file next to this script:
    GMAIL_USER          the Gmail address that sends the alert
    GMAIL_APP_PASSWORD  a Gmail app password (not your normal password)
    ALERT_TO            recipient address (optional, defaults to GMAIL_USER)
    DEFAULT_PRODUCT_URL      product checked when there is no products.json
    DEFAULT_PRICE_THRESHOLD  its threshold
"""

import argparse
import json
import logging
import os
import re
import smtplib
import sys
import time
from datetime import date
from email.message import EmailMessage
from dotenv import load_dotenv

HERE = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(HERE, ".env"))
PRODUCTS_FILE = os.path.join(HERE, "products.json")
STATE_FILE = os.path.join(HERE, "price_state.json")

import requests
from bs4 import BeautifulSoup

# Defaults used when no arguments are given; set them in .env.
DEFAULT_URL = os.getenv("DEFAULT_PRODUCT_URL")
DEFAULT_THRESHOLD = os.getenv("DEFAULT_PRICE_THRESHOLD")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# Amazon moves the price around between layouts; try these in order.
PRICE_SELECTORS = [
    "#corePrice_feature_div .a-offscreen",
    "#corePriceDisplay_desktop_feature_div .a-offscreen",
    "#apex_desktop .a-price .a-offscreen",
    "#priceblock_dealprice",
    "#priceblock_ourprice",
    "#price_inside_buybox",
    ".a-price .a-offscreen",
]

# Struck-through list price ("Prezzo consigliato" / "Prezzo più basso recente").
# The per-unit price (e.g. "/100 ml") also uses .a-text-price, so it is excluded.
LIST_PRICE_SELECTORS = [
    "#corePriceDisplay_desktop_feature_div .basisPrice .a-offscreen",
    "#corePrice_feature_div .basisPrice .a-offscreen",
    "#corePriceDisplay_desktop_feature_div .a-text-price[data-a-strike='true'] .a-offscreen",
    "#corePrice_feature_div .a-text-price[data-a-strike='true'] .a-offscreen",
    "#priceblock_listprice",
    "#listPrice",
]

log = logging.getLogger("price_alert")


def parse_price(text):
    """Turn a price string like '$1,234.56' or '1.234,56 €' into a float."""
    match = re.search(r"\d[\d.,\s]*", text.replace("\xa0", " "))
    if not match:
        return None
    number = match.group(0).strip().replace(" ", "")
    if "," in number and "." in number:
        # Whichever separator comes last is the decimal separator.
        if number.rfind(",") > number.rfind("."):
            number = number.replace(".", "").replace(",", ".")
        else:
            number = number.replace(",", "")
    elif "," in number:
        # '12,99' is a decimal comma; '1,299' is a thousands separator.
        head, _, tail = number.rpartition(",")
        number = f"{head.replace(',', '')}.{tail}" if len(tail) != 3 else number.replace(",", "")
    try:
        return float(number)
    except ValueError:
        return None


def extract_list_price(soup):
    """Return the struck-through list price, or None if the page shows none."""
    for selector in LIST_PRICE_SELECTORS:
        for tag in soup.select(selector):
            if "apex-priceperunit-value" in " ".join(tag.parent.get("class", [])):
                continue
            price = parse_price(tag.get_text())
            if price:
                return price
    return None


def extract_product(html):
    """Return (title, price, list_price) from an Amazon product page."""
    soup = BeautifulSoup(html, "html.parser")

    if soup.find("form", action=re.compile("validateCaptcha")):
        raise RuntimeError("Amazon returned a CAPTCHA page; try again later")

    title_tag = soup.select_one("#productTitle")
    title = title_tag.get_text(strip=True) if title_tag else "Unknown product"

    for selector in PRICE_SELECTORS:
        tag = soup.select_one(selector)
        if tag:
            price = parse_price(tag.get_text())
            if price is not None:
                return title, price, extract_list_price(soup)

    # Fallback: split whole/fraction layout.
    whole = soup.select_one(".a-price-whole")
    if whole:
        fraction = soup.select_one(".a-price-fraction")
        digits = re.sub(r"\D", "", whole.get_text())
        cents = re.sub(r"\D", "", fraction.get_text()) if fraction else "00"
        if digits:
            return title, float(f"{digits}.{cents or '00'}"), extract_list_price(soup)

    raise RuntimeError("Could not find the price on the page")


def fetch_page(url):
    response = requests.get(url, headers=HEADERS, timeout=20)
    response.raise_for_status()
    return response.text


def load_products():
    """Read products.json; fall back to the single product in .env."""
    if os.path.exists(PRODUCTS_FILE):
        with open(PRODUCTS_FILE, encoding="utf-8") as f:
            return json.load(f)
    if DEFAULT_URL and DEFAULT_THRESHOLD:
        return [{"url": DEFAULT_URL, "threshold": float(DEFAULT_THRESHOLD)}]
    return []


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save_state(state):
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)
    os.replace(tmp, STATE_FILE)


def product_key(url):
    """Use the ASIN so the same product matches whatever tracking junk the URL has."""
    match = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{10})", url)
    return match.group(1) if match else url


def send_alert(title, price, reasons, url):
    user = os.environ.get("GMAIL_USER")
    password = os.environ.get("GMAIL_APP_PASSWORD")
    if not user or not password:
        raise RuntimeError("GMAIL_USER and GMAIL_APP_PASSWORD must be set")
    recipient = os.environ.get("ALERT_TO", user)

    msg = EmailMessage()
    msg["Subject"] = f"Price alert: {title[:60]} is now {price:.2f}"
    msg["From"] = user
    msg["To"] = recipient
    msg.set_content(
        f"{title}\n\n"
        f"Current price: {price:.2f}\n"
        + "".join(f"{r}\n" for r in reasons)
        + f"\n{url}\n"
    )

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
        smtp.login(user, password)
        smtp.send_message(msg)


def check_product(product, state, dry_run):
    """Check one product. Returns 0 ok, 1 price not read, 2 email failed."""
    url = product["url"]
    threshold = product.get("threshold")
    min_discount = product.get("min_discount_pct")

    try:
        title, price, list_price = extract_product(fetch_page(url))
    except Exception as exc:
        log.error("Price check failed for %s: %s", product.get("name", url), exc)
        return 1

    key = product_key(url)
    entry = state.setdefault(key, {"first_price": price, "first_seen": date.today().isoformat()})
    entry["last_price"] = price
    entry["last_seen"] = date.today().isoformat()

    if list_price and list_price > price:
        reference, ref_label = list_price, "list price on Amazon"
    else:
        reference, ref_label = entry["first_price"], f"first price recorded on {entry['first_seen']}"
    discount = (reference - price) / reference * 100 if reference else 0.0

    reasons = []
    if threshold is not None and price <= float(threshold):
        reasons.append(f"At or below your threshold of {float(threshold):.2f}")
    if min_discount is not None and discount >= float(min_discount):
        reasons.append(f"{discount:.1f}% off the {ref_label} ({reference:.2f}); you asked for {float(min_discount):g}%")

    log.info("%s: %.2f (threshold %s, %.1f%% off %s %.2f, min discount %s)",
             title, price, threshold, discount, ref_label, reference, min_discount)
    if not reasons:
        return 0

    if dry_run:
        log.info("Alert conditions met (%s); dry run, not sending email", "; ".join(reasons))
        return 0

    try:
        send_alert(title, price, reasons, url)
    except Exception as exc:
        log.error("Could not send email: %s", exc)
        return 2
    log.info("Alert sent")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Email an alert when an Amazon price drops.")
    parser.add_argument("url", nargs="?", help="check only this product URL (default: everything in products.json)")
    parser.add_argument("threshold", nargs="?", type=float, help="alert when the price is at or below this")
    parser.add_argument("--min-discount", type=float, help="with a URL: alert at this percent off or more")
    parser.add_argument("--only", help="check only the products.json entries whose name or URL contains this")
    parser.add_argument("--dry-run", action="store_true", help="check the prices but do not send email")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.url:
        if args.threshold is None and args.min_discount is None:
            parser.error("with a URL, give a threshold and/or --min-discount")
        products = [{"url": args.url, "threshold": args.threshold, "min_discount_pct": args.min_discount}]
    else:
        products = load_products()
        if args.only:
            needle = args.only.lower()
            products = [p for p in products if needle in (p.get("name", "") + p["url"]).lower()]
        if not products:
            parser.error("no products: create products.json, or give a URL and threshold")

    state = load_state()
    worst = 0
    for i, product in enumerate(products):
        if i:
            time.sleep(5)  # space the requests out so Amazon is less likely to answer with a CAPTCHA
        worst = max(worst, check_product(product, state, args.dry_run))
    save_state(state)
    return worst


if __name__ == "__main__":
    sys.exit(main())
