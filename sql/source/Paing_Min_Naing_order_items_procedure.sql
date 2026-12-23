-- Target table (run once)
CREATE TABLE IF NOT EXISTS staging.order_items (
    order_id           TEXT          NOT NULL,
    order_item_id      INT           NOT NULL,
    product_id         TEXT,
    seller_id          TEXT,
    shipping_limit_ts  TIMESTAMP,
    price              NUMERIC(10,2),
    freight_value      NUMERIC(10,2),
    total_value        NUMERIC(10,2),
    updated_at         TIMESTAMP,
    PRIMARY KEY (order_id, order_item_id)
);

-- PROCEDURE SKELETON
CREATE OR REPLACE PROCEDURE staging.load_order_items_incremental()
LANGUAGE plpgsql AS $$
DECLARE
    v_run_id    UUID := gen_random_uuid();
    v_log_id    BIGINT;
    v_wm_from   TIMESTAMP;
    v_wm_to     TIMESTAMP;
    v_read      INT := 0;
    v_rejected  INT := 0;
    v_loaded    INT := 0;
BEGIN
--     TODO 1: make sure a control row for 'order_items' exists,
--             then read last_loaded_ts into v_wm_from

    INSERT INTO staging.etl_control (table_name) VALUES ('order_items')
    ON CONFLICT (table_name) DO NOTHING;

    SELECT last_loaded_ts INTO v_wm_from
    FROM staging.etl_control WHERE table_name = 'order_items';

    -- log start (outside the exception block)
    INSERT INTO staging.etl_log (run_id, step_name, started_at, status, watermark_from)
    VALUES (v_run_id, 'load_order_items_incremental', clock_timestamp(), 'RUNNING', v_wm_from)
    RETURNING log_id INTO v_log_id;

    BEGIN
        DROP TABLE IF EXISTS tmp_order_items_delta;
        CREATE TEMP TABLE tmp_order_items_delta AS
        SELECT d.*,
               CASE
                   -- TODO 2: the 5 DQ rules, in priority order
                   WHEN d.order_id IS NULL OR d.order_item_id IS NULL THEN 'NULL_KEY'
                   WHEN d.price IS NULL OR d.price <= 0 THEN 'INVALID_PRICE'
                   WHEN d.freight_value < 0 THEN 'NEGATIVE_FREIGHT'
                   WHEN NOT EXISTS (SELECT 1 FROM staging.orders o WHERE o.order_id = d.order_id) THEN 'ORPHAN_ORDER'
                   WHEN NOT EXISTS (SELECT 1 FROM staging.products p WHERE p.product_id = d.product_id) THEN 'ORPHAN_PRODUCT'
               END AS dq_reason
        FROM (
            SELECT DISTINCT ON (order_id, order_item_id)
                   order_id, order_item_id, product_id, seller_id,
                   shipping_limit_date AS shipping_limit_ts,
                   price, freight_value,
                   -- TODO 3: derived column total_value
                    price + freight_value AS total_value
            FROM raw.order_items oi
            WHERE -- TODO 4: the incremental filter
            oi.shipping_limit_date > v_wm_from
            ORDER BY order_id, order_item_id, oi.shipping_limit_date DESC
        ) d;

        -- TODO 5: count rows into v_read and v_rejected
        SELECT COUNT(*), count(*) FILTER ( WHERE dq_reason IS NOT NULL ) INTO v_read, v_rejected
        FROM tmp_order_items_delta;

        -- TODO 6: insert rejected rows into staging.rejected_rows
        INSERT INTO staging.rejected_rows(run_id, table_name, business_key, reason, row_data)
        SELECT v_run_id,'order_items',order_id || '-' || order_item_id, dq_reason, to_jsonb(t) - 'dq_reason'
        FROM tmp_order_items_delta t
        WHERE dq_reason IS NOT NULL;

        -- TODO 7: upsert clean rows into staging.order_items
        INSERT INTO staging.order_items AS oi
            (order_id, order_item_id, product_id, seller_id, shipping_limit_ts,
             price, freight_value, total_value, updated_at )
        SELECT order_id, order_item_id, product_id, seller_id, shipping_limit_ts,
               price, freight_value, total_value, now()
        FROM tmp_order_items_delta
        WHERE dq_reason IS NULL
        ON CONFLICT (order_id, order_item_id) DO UPDATE
        SET product_id = EXCLUDED.product_id,
            seller_id = EXCLUDED.seller_id,
            shipping_limit_ts = EXCLUDED.shipping_limit_ts,
            price = EXCLUDED.price,
            freight_value = EXCLUDED.freight_value,
            total_value = EXCLUDED.total_value,
            updated_at = now();
        GET DIAGNOSTICS v_loaded = ROW_COUNT;

        -- TODO 8: move the watermark forward (only if rows were read)
        SELECT MAX(shipping_limit_ts) INTO v_wm_to FROM tmp_order_items_delta;
        IF v_wm_to IS NOT NULL THEN
            UPDATE staging.etl_control
            SET last_loaded_ts = v_wm_to
            WHERE table_name = 'order_items';
        ELSE
            v_wm_to := v_wm_from;
        END IF;

        UPDATE staging.etl_log
        SET status = 'SUCCESS', finished_at = clock_timestamp(),
            rows_read = v_read, rows_loaded = v_loaded, rows_rejected = v_rejected,
            watermark_to = v_wm_to
        WHERE log_id = v_log_id;

        RAISE NOTICE 'order_items incremental: read %, loaded %, rejected %, watermark % -> %',
                     v_read, v_loaded, v_rejected, v_wm_from, v_wm_to;

    EXCEPTION WHEN OTHERS THEN
        -- TODO 9: mark the log row FAILED with SQLERRM, then RAISE WARNING
        UPDATE staging.etl_log
        SET status = 'FAILED', finished_at = clock_timestamp(), message = SQLERRM
        WHERE log_id = v_log_id;
        RAISE WARNING 'load_order_items_incremental FAILED %', SQLERRM;
    END;
END $$;


-- DQ CHECKS
CREATE OR REPLACE PROCEDURE staging.run_dq_checks()
LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO staging.dq_check_result(run_at, check_name, failed_rows, status)
    SELECT now(), check_name, failed_rows,
           CASE
               WHEN failed_rows = 0 THEN 'PASS' ELSE 'FAIL'
           END
    FROM(
        SELECT 'orders_with_no_products' AS check_name, count(*)::INT as failed_rows
        FROM staging.order_items oi
        LEFT JOIN staging.products p on oi.product_id = p.product_id
        WHERE p.product_id IS NULL
        UNION ALL
        SELECT 'negative_amounts', count(*)::INT
        FROM staging.order_items WHERE price < 0 OR freight_value < 0
        UNION ALL
        SELECT 'items_without_order', count(*)::INT
        FROM staging.order_items oi
        LEFT JOIN staging.orders o ON o.order_id = oi.order_id
        WHERE o.order_id IS NULL
        UNION ALL
        SELECT 'orders_without_items', count(*)::INT
        FROM staging.orders o
        WHERE NOT EXISTS(select 1 from staging.order_items oi WHERE oi.order_id = o.order_id)
        ) c;
END $$;