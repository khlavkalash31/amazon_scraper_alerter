# Amazon price alert

Checks an Amazon product page, reads the price, and emails you through Gmail when
the price is below your threshold. Designed to run at every login.

## Install

```bash
cd /path/to/amazon-price-alert
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Gmail app password

Gmail won't accept your normal password over SMTP. Create an app password:

1. Turn on 2-Step Verification for your Google account.
2. Go to https://myaccount.google.com/apppasswords, create one (name it e.g. "price alert").
3. Copy the 16-character password.

Put the credentials in `.env` in the project folder (start from `.env.example`),
as plain `KEY=value` lines. The script loads it automatically.

```bash
cp .env.example .env
chmod 600 .env
```

## Usage

List the products to watch in `products.json`. Each one alerts when its price is at or below
`threshold`, **or** when it is at least `min_discount_pct` percent off its reference price
(use `null` to turn a rule off):

```json
[
  {"name": "Versace Eros EDT", "url": "https://www.amazon.it/dp/B00B4TR3KG", "threshold": 60, "min_discount_pct": 10}
]
```

The reference price is the struck-through list price Amazon shows, when there is one; otherwise it is
the first price the script recorded for that product, kept in `price_state.json` (delete an entry there
to reset it). Without `products.json` the script falls back to `DEFAULT_PRODUCT_URL` and
`DEFAULT_PRICE_THRESHOLD` in `.env`.

Use `run_price_alert.sh`; any arguments are passed through to `price_alert.py`:

```bash
# Checks every product in products.json
./run_price_alert.sh

# Only the products whose name or URL contains "eros"
./run_price_alert.sh --only eros

# One-off product: threshold and/or minimum discount
./run_price_alert.sh "https://www.amazon.it/dp/XXXXXXXXXX" 49.99 --min-discount 10

# Check the price without sending an email
./run_price_alert.sh --dry-run
```

Exit codes (worst across products): `0` ok, `1` could not read a price, `2` could not send an email.

## Run at every login

`price-alert.desktop` is a GNOME autostart entry that runs `run_price_alert.sh --at-login` each time
you log in to the desktop. In that mode the script waits up to 2 minutes for the network and appends
its output to `logs/price_alert.log`.

```bash
ln -sf "$PWD/price-alert.desktop" ~/.config/autostart/price-alert.desktop   # enable
rm ~/.config/autostart/price-alert.desktop                                   # disable
```

The entry uses the absolute path `/home/flavio/amazon_scraper_alert`; edit `Exec=` if you move the project.
It runs on login, not on screen unlock or resume from suspend.

## Notes

- You'll get an email on every login while a product meets one of its rules.
- Amazon sometimes answers scrapers with a CAPTCHA page. The script logs that and exits with code 1;
  running once per login keeps this rare.
- Price parsing handles both `$1,234.56` and `1.234,56 €` formats, so other Amazon domains work too.
