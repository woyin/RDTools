-- Historical revision 20260928_0005; source: 20260928_0005_approval_action_manifest.py
ALTER TABLE approval_requests DROP COLUMN approval_manifest_hash;

ALTER TABLE approval_requests DROP COLUMN approval_manifest_json;
