-- Historical revision ef4a7b890123; source: ef4a7b890123_add_mfa_and_password_history.py
ALTER TABLE users DROP COLUMN password_history;

ALTER TABLE users DROP COLUMN mfa_secret;

ALTER TABLE users DROP COLUMN mfa_enabled;
