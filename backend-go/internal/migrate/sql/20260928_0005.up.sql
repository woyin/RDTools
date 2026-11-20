-- Historical revision 20260928_0005; source: 20260928_0005_approval_action_manifest.py
ALTER TABLE approval_requests ADD COLUMN approval_manifest_json TEXT;

ALTER TABLE approval_requests ADD COLUMN approval_manifest_hash VARCHAR(64);
