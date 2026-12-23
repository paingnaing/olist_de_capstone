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
ORDER_PATH = DATA_DIR / "olist_orders_dataset.csv"
CUSTOMER_PATH = DATA_DIR / "olist_customers_dataset.csv"
OUT_DIR = BASE_DIR / output_dir / "customer_state"

df_order = pd.read_csv(ORDER_PATH,
                       dtype={"order_id":str, "customer_id":str, "order_status":str},
                       parse_dates=["order_purchase_timestamp", "order_approved_at",
                                    "order_delivered_carrier_date", "order_delivered_customer_date",
                                    "order_estimated_delivery_date"])
df_order = df_order.dropna(subset=["customer_id"])

df_customer = pd.read_csv(CUSTOMER_PATH,
                          dtype={"customer_id":str, "customer_unique_id":str, 
                                 "customer_zip_code_prefix":str, "customer_city":str,"customer_state":str})
df_customer = df_customer.dropna(subset=["customer_id"])

df = df_order.merge(df_customer, on='customer_id', how="inner")

shutil.rmtree(OUT_DIR, ignore_errors=True)
OUT_DIR.mkdir(parents=True, exist_ok=True)
df.to_parquet(OUT_DIR, compression="snappy", partition_cols=["customer_state"], index=False)

sp = pd.read_parquet(
    OUT_DIR, filters=[("customer_state", "==", "SP")]
)

print("customer state total rows :", len(sp))
print("folders :", sum(1 for p in OUT_DIR.iterdir() if p.is_dir()))