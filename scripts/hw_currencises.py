
import logging
import os
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus

import pandas as pd
import requests
from dotenv import load_dotenv
from sqlalchemy import create_engine, text, URL

BASE_DIR = Path(__file__).parent.parent   
load_dotenv(BASE_DIR / ".env")                      

EXCHANGE_API_URL = os.getenv("EXCHANGE_API_URL")
EXCHANGE_API_KEY = os.getenv("EXCHANGE_API_KEY")

OUT_DIR = BASE_DIR/ os.getenv("OUTPUT_DIR") / "currencise_parquet"
OUT_DIR.mkdir(parents=True, exist_ok=True)

FAILED_FILE = OUT_DIR / 'failed_currencies.json'
MAX_TRIES = 3

DB_USER = os.getenv("DB_USER")
DB_PASSWORD = os.getenv("DB_PASSWORD")
DB_HOST = os.getenv("DB_HOST")
DB_PORT = os.getenv("DB_PORT")
DB_NAME = os.getenv("DB_NAME")

DB_URL = URL.create(
    drivername="postgresql+psycopg2",
    username= DB_USER,
    password= DB_PASSWORD,
    host= DB_HOST,
    port= DB_PORT,
    database= DB_NAME
)

CURRENCIES = {
  "us_dollar":    "USD",
  "thai_baht":    "THB",
  "euro":         "EUR",
  "japanese_yen": "JPY", 
  "myanmar_kyat": "MMK"
}

if FAILED_FILE.exists():
    previous = json.loads(FAILED_FILE.read_text())
    CURRENCIES = {x:y for x, y in CURRENCIES.items() if x in previous}
    print("Rerunning only previous failures:", list(CURRENCIES))

def get_rate(code):
    url = (f"{EXCHANGE_API_URL}/{EXCHANGE_API_KEY}/pair/BRL/{code}")
    data = requests.get(url, timeout=10).json()
    if data["result"] != "success":
        raise RuntimeError(data["error-type"])
    return data["conversion_rate"]

ok, failed = {}, {}
for name, code in CURRENCIES.items():
    try:
        rate = get_rate(code)
        df = pd.DataFrame(
            {
                "base_currency": ["BRL"],
                "target_currency": ["name"],
                "rate": [f"{rate}"]
            }
        )
        df.to_parquet(OUT_DIR/f"order_items_{name}.parquet", index=False)
        ok[name] = name
        print(f"OK {name}: 1 BRL = {rate} {code}")
    except Exception as e:
        failed[name] = f"{type(e).__name__}: {e}"
        print(f"Failed: {name} {type(e).__name__}")
        if len(failed) >= MAX_TRIES:
            print(f"{len(failed)} currencies failed. Please check the name/code.")
            break

print("\n========== RUN REPORT ==========")
print(f"loaded : {len(ok)} rows. Failed : {len(failed)} rows")
for currency, reason in failed.items():
    print(f"{currency}: {reason}")
print("================================")

if failed:
    FAILED_FILE.write_text(json.dumps(failed, indent=1))
    print(f"\n Saved failures to {FAILED_FILE.name} - fix them and run again")
elif FAILED_FILE.exists():
    FAILED_FILE.unlink()
    print(f"\nAll failure fixed - failed.json removed")

