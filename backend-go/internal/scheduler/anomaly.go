package scheduler

import "time"

// AnomalyScan is the scheduled kind that rescans project metrics for anomalies.
// One intent is enqueued per active project per UTC day; the scan itself is
// idempotent because metric_anomalies dedupes on (project_id, dedupe_key).
const AnomalyScan = "anomaly_scan"

// AnomalyWindow returns the UTC day window used for anomaly scan idempotency.
func AnomalyWindow(t time.Time) time.Time { return Day(t) }
