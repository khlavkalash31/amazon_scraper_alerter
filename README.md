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

```bash
# Uses DEFAULT_URL and DEFAULT_THRESHOLD from the top of price_alert.py
.venv/bin/python price_alert.py

# Custom product and threshold
.venv/bin/python price_alert.py "https://www.amazon.com/dp/XXXXXXXXXX" 49.99

# Check the price without sending an email
.venv/bin/python price_alert.py --dry-run
```

Edit `DEFAULT_URL` and `DEFAULT_THRESHOLD` at the top of `price_alert.py` to change the defaults.

Exit codes: `0` ok (alert sent or not needed), `1` could not read the price, `2` could not send the email.

## Run at every login

`price-alert.service` is a systemd user service that runs the check each time you log in,
after waiting up to 2 minutes for the network. It reads credentials from `.env`.

```bash
ln -sf "$PWD/price-alert.service" ~/.config/systemd/user/price-alert.service
systemctl --user daemon-reload
systemctl --user enable price-alert.service
```

The unit assumes the project lives in `~/amazon_scraper_alert`; edit the paths if you move it.
To add a URL and threshold, append them to the `ExecStart=` line.

```bash
systemctl --user start price-alert.service    # run it now
journalctl --user -u price-alert.service      # see the output
systemctl --user disable price-alert.service  # stop running at login
```

## Notes

- You'll get an email on every login while the price stays below the threshold.
- Amazon sometimes answers scrapers with a CAPTCHA page. The script logs that and exits with code 1;
  running once per login keeps this rare.
- Price parsing handles both `$1,234.56` and `1.234,56 €` formats, so other Amazon domains work too.
