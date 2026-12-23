
-- ORIGINAL WATERMARK FOR BACKUP
CREATE TEMP TABLE order_items_watermark_backup AS
SELECT table_name, last_loaded_ts
FROM staging.etl_control
WHERE table_name = 'order_items';
SELECT * FROM order_items_watermark_backup;

-- TEST USE CASES
-- order_id = 00010242fe8c5a6d1ba2dd792cb16214 ,
-- product_id = 4244733e06e7ecb4970a6e2683c13e61,
-- seller_id = 48436dade18ac8b2bce089ec2a041202
INSERT INTO raw.order_items VALUES (
'00010242fe8c5a6d1ba2dd792cb16214', 900, '4244733e06e7ecb4970a6e2683c13e61',
'48436dade18ac8b2bce089ec2a041202',TIMESTAMP '2030-01-01 00:00:00.000000',
40, 30)
RETURNING order_id, order_item_id;

-- FORCED FAILED LOGS
INSERT INTO raw.order_items VALUES (
'00010242fe8c5a6d1ba2dd792cb16214', 901, '4244733e06e7ecb4970a6e2683c13e61',
'48436dade18ac8b2bce089ec2a041202',TIMESTAMP '2030-01-01 00:00:00.000000',
0, 0)
RETURNING order_id, order_item_id;

CALL staging.load_order_items_incremental();

CALL staging.run_dq_checks();

truncate staging.order_items;
