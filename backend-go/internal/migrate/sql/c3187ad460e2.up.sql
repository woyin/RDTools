-- Historical revision c3187ad460e2; source: c3187ad460e2_persist_run_dispatch_mode.py
ALTER TABLE agent_runs ADD COLUMN execution_mode VARCHAR(20) DEFAULT 'legacy' NOT NULL;

UPDATE agent_runs SET execution_mode = 'durable' WHERE EXISTS (SELECT 1 FROM execution_jobs WHERE execution_jobs.agent_run_id = agent_runs.id AND execution_jobs.lineage_status = 'bound');
