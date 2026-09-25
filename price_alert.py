#!/usr/bin/env python3
"""Check an Amazon product price and send a Gmail alert when it drops below a threshold.

Meant to be run at login (see price-alert.service). Gmail credentials are read from
environment variables, or from a .env file next to this script:
    GMAIL_USER          the Gmail address that sends the alert
    GMAIL_APP_PASSWORD  a Gmail app password (not your normal password)
    ALERT_TO            recipient address (optional, defaults to GMAIL_USER)
"""

import argparse
import logging
import os
import re
import smtplib
import sys
from email.message import EmailMessage
from dotenv import load_dotenv

load_dotenv()

import requests
from bs4 import BeautifulSoup

# Defaults used when no arguments are given. Replace with your own product and target price.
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

log = logging.getLogger("price_alert")


def load_env_file(path):
    """Load KEY=value lines from path into os.environ, without overriding existing variables."""
    try:
        with open(path) as f:
            lines = f.readlines()
    except FileNotFoundError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.removeprefix("export ").partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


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


def extract_product(html):
    """Return (title, price) from an Amazon product page."""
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
                return title, price

    # Fallback: split whole/fraction layout.
    whole = soup.select_one(".a-price-whole")
    if whole:
        fraction = soup.select_one(".a-price-fraction")
        digits = re.sub(r"\D", "", whole.get_text())
        cents = re.sub(r"\D", "", fraction.get_text()) if fraction else "00"
        if digits:
            return title, float(f"{digits}.{cents or '00'}")

    raise RuntimeError("Could not find the price on the page")


def fetch_page(url):
    response = requests.get(url, headers=HEADERS, timeout=20)
    response.raise_for_status()
    return response.text


def send_alert(title, price, threshold, url):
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
        f"Your threshold: {threshold:.2f}\n\n"
        f"{url}\n"
    )

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
        smtp.login(user, password)
        smtp.send_message(msg)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Email an alert when an Amazon price drops below a threshold.")
    parser.add_argument("url", nargs="?", default=DEFAULT_URL, help=f"product page URL (default: {DEFAULT_URL})")
    parser.add_argument("threshold", nargs="?", type=float, default=DEFAULT_THRESHOLD,
                        help=f"alert when the price is below this (default: {DEFAULT_THRESHOLD})")
    parser.add_argument("--dry-run", action="store_true", help="check the price but do not send email")
    args = parser.parse_args(argv)

    load_env_file(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    try:
        title, price = extract_product(fetch_page(args.url))
    except Exception as exc:
        log.error("Price check failed for %s: %s", args.url, exc)
        return 1

    log.info("%s: %.2f (threshold %.2f)", title, price, args.threshold)
    if price >= args.threshold:
        return 0

    if args.dry_run:
        log.info("Below threshold; dry run, not sending email")
        return 0

    try:
        send_alert(title, price, args.threshold, args.url)
    except Exception as exc:
        log.error("Could not send email: %s", exc)
        return 2
    log.info("Alert sent")
    return 0


if __name__ == "__main__":
    sys.exit(main())
