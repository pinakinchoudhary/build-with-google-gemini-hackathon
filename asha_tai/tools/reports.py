"""P1: supervisor reports over the BigQuery mirror. The model never writes SQL: it picks a named report and
typed parameters; every query has a maximum-bytes-billed limit (config.BQ_MAX_BYTES_BILLED)."""
from __future__ import annotations

from google.cloud import bigquery

from .. import config, store


def _ds() -> str:
    return f"`{config.PROJECT}.{config.BQ_DATASET}`"


REPORTS = {
    "red_cases": {
        "desc": "RED triage visits in the last N days, with patient and village.",
        "sql": lambda: f"""
SELECT JSON_VALUE(v.data,'$.date') AS date, JSON_VALUE(p.data,'$.name') AS patient,
       JSON_VALUE(p.data,'$.village') AS village, JSON_VALUE(v.data,'$.asha_id') AS asha,
       ARRAY_TO_STRING(JSON_VALUE_ARRAY(v.data,'$.rules_fired'), ', ') AS rules
FROM {_ds()}.visits_latest v LEFT JOIN {_ds()}.patients_latest p ON JSON_VALUE(v.data,'$.patient_id') = p.id
WHERE JSON_VALUE(v.data,'$.triage_level') = 'RED'
  AND DATE(JSON_VALUE(v.data,'$.date')) >= DATE_SUB(CURRENT_DATE('Asia/Kolkata'), INTERVAL @days DAY)
ORDER BY date DESC LIMIT 50""",
    },
    "overdue_visits_by_village": {
        "desc": "Pregnant women whose next home visit is overdue, counted by village (with names).",
        "sql": lambda: f"""
SELECT JSON_VALUE(data,'$.village') AS village, COUNT(*) AS overdue,
       STRING_AGG(JSON_VALUE(data,'$.name'), ', ' ORDER BY JSON_VALUE(data,'$.next_visit_due') LIMIT 8) AS women
FROM {_ds()}.patients_latest
WHERE JSON_VALUE(data,'$.category') = 'anc'
  AND DATE(JSON_VALUE(data,'$.next_visit_due')) < CURRENT_DATE('Asia/Kolkata')
GROUP BY village ORDER BY overdue DESC""",
    },
    "pending_claims": {
        "desc": "Scheme claims drafted but not yet paid, with amount and missing documents.",
        "sql": lambda: f"""
SELECT JSON_VALUE(c.data,'$.scheme') AS scheme, JSON_VALUE(p.data,'$.name') AS patient,
       JSON_VALUE(p.data,'$.village') AS village, CAST(JSON_VALUE(c.data,'$.amount_inr') AS INT64) AS amount_inr,
       JSON_VALUE(c.data,'$.status') AS status,
       ARRAY_TO_STRING(JSON_VALUE_ARRAY(c.data,'$.missing_documents'), ', ') AS missing_documents
FROM {_ds()}.claims_latest c LEFT JOIN {_ds()}.patients_latest p ON JSON_VALUE(c.data,'$.patient_id') = p.id
WHERE JSON_VALUE(c.data,'$.status') != 'paid' ORDER BY scheme LIMIT 50""",
    },
    "visits_per_asha": {
        "desc": "Home visits logged per ASHA in the last N days, split by triage level.",
        "sql": lambda: f"""
SELECT JSON_VALUE(data,'$.asha_id') AS asha, COUNT(*) AS visits,
       COUNTIF(JSON_VALUE(data,'$.triage_level')='RED') AS red,
       COUNTIF(JSON_VALUE(data,'$.triage_level')='YELLOW') AS yellow,
       COUNTIF(JSON_VALUE(data,'$.triage_level')='GREEN') AS green,
       COUNTIF(JSON_VALUE(data,'$.source')='voice') AS by_voice
FROM {_ds()}.visits_latest
WHERE DATE(JSON_VALUE(data,'$.date')) >= DATE_SUB(CURRENT_DATE('Asia/Kolkata'), INTERVAL @days DAY)
GROUP BY asha ORDER BY visits DESC""",
    },
    "referral_outcomes": {
        "desc": "Referrals by status (pending_approval / approved / sent_back) in the last N days, with time to decision.",
        "sql": lambda: f"""
SELECT JSON_VALUE(data,'$.status') AS status, COUNT(*) AS referrals,
       ROUND(AVG(TIMESTAMP_DIFF(TIMESTAMP(JSON_VALUE(data,'$.decided_at')), TIMESTAMP(JSON_VALUE(data,'$.created_at')), SECOND))/60, 1) AS avg_minutes_to_decision
FROM {_ds()}.referrals_latest
WHERE DATE(TIMESTAMP(JSON_VALUE(data,'$.created_at'))) >= DATE_SUB(CURRENT_DATE('Asia/Kolkata'), INTERVAL @days DAY)
GROUP BY status""",
    },
}


def supervisor_report(report: str, days: int = 7) -> dict:
    """Run one named supervisor report over the analytics mirror (BigQuery). Never invent numbers.

    Args:
      report: one of "red_cases", "overdue_visits_by_village", "pending_claims", "visits_per_asha", "referral_outcomes".
      days: look-back window in days for reports that use one (1-90, default 7).
    """
    if report not in REPORTS:
        return {"status": "invalid_argument", "valid_options": {k: v["desc"] for k, v in REPORTS.items()}}
    days = max(1, min(int(days or 7), 90))
    sql = REPORTS[report]["sql"]()
    params = [bigquery.ScalarQueryParameter("days", "INT64", days)] if "@days" in sql else []
    try:
        rows = store.run_query(sql, params)
    except Exception as e:
        return {"status": "error", "message": f"report failed: {str(e)[:200]}"}
    for r in rows:
        for k, v in list(r.items()):
            if hasattr(v, "isoformat"):
                r[k] = v.isoformat()
    return {"status": "ok", "report": report, "description": REPORTS[report]["desc"], "days": days,
            "rows": rows, "row_count": len(rows), "source": f"BigQuery {config.BQ_DATASET} (mirror of mock HMIS)"}


REPORT_TOOLS = [supervisor_report]
