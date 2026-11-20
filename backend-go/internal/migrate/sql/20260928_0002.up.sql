-- Historical revision 20260928_0002; source: 20260928_0002_system_scheduled_jobs.py
ALTER TABLE execution_jobs DROP CONSTRAINT ck_job_lineage_status;

ALTER TABLE execution_jobs ADD CONSTRAINT ck_job_lineage_status CHECK ((lineage_status = 'bound' AND (agent_run_id IS NOT NULL OR coding_run_id IS NOT NULL)) OR (lineage_status = 'legacy_unresolved' AND agent_run_id IS NULL AND coding_run_id IS NULL) OR (lineage_status = 'system' AND action = 'scheduled_task' AND agent_run_id IS NULL AND coding_run_id IS NULL));
