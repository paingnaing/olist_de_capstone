import os
import shutil
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent   
load_dotenv(BASE_DIR / ".env")                      

data_dir = os.getenv("DATA_DIR")
output_dir = os.getenv("OUTPUT_DIR")
if not data_dir or not output_dir:
    raise RuntimeError("DATA_DIR and OUTPUT_DIR must be set in the .env file in the project root.")

DATA_DIR = BASE_DIR / data_dir
CSV_PATH = DATA_DIR / "olist_order_reviews_dataset.csv"
OUT_DIR = BASE_DIR / output_dir / "raw_parquet"

df = pd.read_csv(CSV_PATH)
df["review_creation_date"] = pd.to_datetime(df["review_creation_date"], errors="coerce")
df["review_answer_timestamp"] = pd.to_datetime(df["review_answer_timestamp"], errors="coerce")

bad = df["review_creation_date"].isna().sum()
bad1 = df["review_answer_timestamp"].isna().sum()
print(bad, "unparseable creation date rows",bad1, "unparseable answer timestamp rows" )
if bad:
    df = df.dropna(subset=["review_creation_date"])
if bad1:
    df = df.dropna(subset=["review_answer_timestamp"])

OUT_DIR.mkdir(parents=True, exist_ok=True)
df.to_parquet(OUT_DIR/"reviews_parquet", index=False)

all_reviews = pd.read_parquet(OUT_DIR)
print("all rows:", len(all_reviews))

df_parquet = pd.read_parquet(OUT_DIR)
print(df_parquet)
