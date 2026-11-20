-- Historical revision ef4a7b890123; source: ef4a7b890123_add_mfa_and_password_history.py
ALTER TABLE users ADD COLUMN mfa_enabled BOOLEAN DEFAULT false NOT NULL;

ALTER TABLE users ADD COLUMN mfa_secret VARCHAR(64);

ALTER TABLE users ADD COLUMN password_history VARCHAR(1500);
