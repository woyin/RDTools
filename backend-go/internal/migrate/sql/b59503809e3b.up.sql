-- Historical revision b59503809e3b; source: b59503809e3b_execution_job_cancel_column.py
ALTER TABLE execution_jobs ADD COLUMN finished_cancel TIMESTAMP WITH TIME ZONE;
