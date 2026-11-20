-- Historical revision 9506556d8ed5; source: 9506556d8ed5_execution_jobs_and_attempts.py
DROP INDEX ix_execution_attempts_status;

DROP INDEX ix_execution_attempts_job_id;

DROP TABLE execution_attempts;

DROP INDEX ix_execution_jobs_status_available;

DROP INDEX ix_execution_jobs_status;

DROP INDEX ix_execution_jobs_project_id;

DROP TABLE execution_jobs;
