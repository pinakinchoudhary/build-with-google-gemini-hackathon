"""Create the BigQuery mirror tables and `<name>_latest` views (idempotent)."""
from google.cloud import bigquery

from asha_tai import config, store

SCHEMA = [
    bigquery.SchemaField("id", "STRING", mode="REQUIRED"),
    bigquery.SchemaField("op", "STRING"),
    bigquery.SchemaField("epoch", "INT64"),
    bigquery.SchemaField("written_at", "TIMESTAMP"),
    bigquery.SchemaField("data", "JSON"),
]

client = store.bq()
ds = f"{config.PROJECT}.{config.BQ_DATASET}"
for name in store.MIRRORED:
    t = bigquery.Table(f"{ds}.{name}", schema=SCHEMA)
    t.time_partitioning = None
    client.create_table(t, exists_ok=True)
    # The current epoch is the newest one in `patients` (every reset re-seeds patients).
    epoch_filter = "" if name == "usage" else f"WHERE epoch = (SELECT MAX(epoch) FROM `{ds}.patients`)"
    view = bigquery.Table(f"{ds}.{name}_latest")
    view.view_query = f"""
SELECT id, written_at, data FROM (
  SELECT *, ROW_NUMBER() OVER (PARTITION BY id ORDER BY written_at DESC) AS rn
  FROM `{ds}.{name}` {epoch_filter}
) WHERE rn = 1 AND op != 'delete'"""
    client.delete_table(view, not_found_ok=True)
    client.create_table(view)
    print("ok", name, "+ view")
