
import os
import sys
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import psycopg2
from dotenv import load_dotenv

STEP_NAME = "load_fact_order_items"
CONTROL_KEY = "fact_order_items"      
LOOKBACK = "3 days"                   


BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DB = dict(
    host=os.getenv("DB_HOST", "localhost"),
    port=os.getenv("DB_PORT", "5433"),
    dbname=os.getenv("DB_NAME"),
    user=os.getenv("DB_USER"),
    password=os.getenv("DB_PASSWORD"),
)


# ---------------------------------------------------------------------
# SQL
# ---------------------------------------------------------------------

READ_WATERMARK_SQL = """
    SELECT last_loaded_ts
    FROM staging.etl_control
    WHERE table_name = %s;
"""


COUNT_NEW_SQL = """
    SELECT COUNT(*)
    FROM staging.order_items i
    JOIN staging.orders o ON o.order_id = i.order_id
    WHERE o.purchase_ts >= COALESCE(%(wm_from)s::timestamp - %(lookback)s::interval, '-infinity');
"""

LOAD_SQL = """
    INSERT INTO dw.fact_order_items
           (order_id, order_item_id, customer_key, product_key, seller_key,
            purchase_date_key, delivered_date_key, estimated_date_key,
            order_status, price, freight_value)
    SELECT i.order_id,
           i.order_item_id,
           COALESCE(dc.customer_key, -1),
           COALESCE(dp.product_key,  -1),
           COALESCE(ds.seller_key,   -1),
           COALESCE(d_pur.date_key,  -1),
           COALESCE(d_del.date_key,  -1),          
           COALESCE(d_est.date_key,  -1),
           o.order_status,
           i.price,
           i.freight_value
    FROM staging.order_items i
    JOIN      staging.orders   o     ON o.order_id      = i.order_id
    LEFT JOIN dw.dim_customer  dc    ON dc.customer_id  = o.customer_id
    LEFT JOIN dw.dim_product   dp    ON dp.product_id   = i.product_id
    LEFT JOIN dw.dim_seller    ds    ON ds.seller_id    = i.seller_id
    LEFT JOIN dw.dim_date      d_pur ON d_pur.full_date = o.purchase_ts::DATE
    LEFT JOIN dw.dim_date      d_del ON d_del.full_date = o.delivered_customer_ts::DATE
    LEFT JOIN dw.dim_date      d_est ON d_est.full_date = o.estimated_delivery_ts::DATE
    WHERE o.purchase_ts >= COALESCE(%(wm_from)s::timestamp - %(lookback)s::interval, '-infinity')
    ON CONFLICT (order_id, order_item_id) DO UPDATE     
    SET customer_key       = EXCLUDED.customer_key,
        product_key        = EXCLUDED.product_key,
        seller_key         = EXCLUDED.seller_key,
        delivered_date_key = EXCLUDED.delivered_date_key,
        estimated_date_key = EXCLUDED.estimated_date_key,
        order_status       = EXCLUDED.order_status,
        price              = EXCLUDED.price,
        freight_value      = EXCLUDED.freight_value
    WHERE (dw.fact_order_items.customer_key, dw.fact_order_items.product_key,
           dw.fact_order_items.seller_key, dw.fact_order_items.delivered_date_key,
           dw.fact_order_items.estimated_date_key, dw.fact_order_items.order_status,
           dw.fact_order_items.price, dw.fact_order_items.freight_value)
          IS DISTINCT FROM                                
          (EXCLUDED.customer_key, EXCLUDED.product_key, EXCLUDED.seller_key,
           EXCLUDED.delivered_date_key, EXCLUDED.estimated_date_key,
           EXCLUDED.order_status, EXCLUDED.price, EXCLUDED.freight_value);
"""


MAX_PURCHASE_TS_SQL = """
    SELECT GREATEST(MAX(o.purchase_ts), %(wm_from)s::timestamp)
    FROM staging.order_items i 
    JOIN staging.orders o ON o.order_id = i.order_id
    WHERE o.purchase_ts >= COALESCE(%(wm_from)s::timestamp - %(lookback)s::interval, '-infinity');
"""


UPDATE_WATERMARK_SQL = """
    UPDATE staging.etl_control
    SET last_loaded_ts = %s
    WHERE table_name = %s;
"""
INSERT_WATERMARK_SQL = """
    INSERT INTO staging.etl_control (table_name, last_loaded_ts)
    VALUES (%s, %s);
"""

# Step 3: one row per run
LOG_SQL = """
    INSERT INTO staging.etl_log
        (run_id, step_name, started_at, finished_at, status,
         rows_read, rows_loaded, rows_rejected,
         watermark_from, watermark_to, message)
    VALUES (%s, %s, %s, now(), %s, %s, %s, %s, %s, %s, %s);
"""


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------

def read_watermark(cur):
    cur.execute(READ_WATERMARK_SQL, (CONTROL_KEY,))
    row = cur.fetchone()
    return row[0] if row else None


def max_purchase_ts(cur, wm_from):
    cur.execute(MAX_PURCHASE_TS_SQL, {"wm_from": wm_from, "lookback": LOOKBACK})
    return cur.fetchone()[0]


def update_watermark(cur, wm_to):
    cur.execute(UPDATE_WATERMARK_SQL, (wm_to, CONTROL_KEY))
    if cur.rowcount == 0:                       
        cur.execute(INSERT_WATERMARK_SQL, (CONTROL_KEY, wm_to))


# ---------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------

def main():
    run_id, started = str(uuid4()), datetime.now()
    wm_from = None          
    rows_read = 0

    conn = psycopg2.connect(**DB)
    try:

        with conn, conn.cursor() as cur:

            cur.execute("CALL dw.upsert_dims();")

            wm_from = read_watermark(cur)                          

            cur.execute(COUNT_NEW_SQL, {"wm_from": wm_from, "lookback": LOOKBACK})
            rows_read = cur.fetchone()[0]

            wm_to = max_purchase_ts(cur, wm_from)                  

            cur.execute(LOAD_SQL, {"wm_from": wm_from, "lookback": LOOKBACK})   
            rows_loaded = cur.rowcount     

            update_watermark(cur, wm_to)

            cur.execute(LOG_SQL, (run_id, STEP_NAME, started,      
                                  "success", rows_read, rows_loaded,
                                  rows_read - rows_loaded,         
                                  wm_from, wm_to, None))

        print(f"success  read={rows_read}  loaded={rows_loaded}  "
              f"watermark {wm_from} -> {wm_to}")

    except Exception as e:

        with conn, conn.cursor() as cur:
            cur.execute(LOG_SQL, (run_id, STEP_NAME, started,
                                  "failed", rows_read, 0, 0,
                                  wm_from, wm_from,                
                                  str(e)[:1000]))
        print(f"failed: {e}", file=sys.stderr)
        raise                                                      

    finally:
        conn.close()


if __name__ == "__main__":
    main()
