-- Historical revision 20260713_0015; source: 20260713_0015_user_lifecycle.py
ALTER TABLE users ADD COLUMN must_change_password BOOLEAN DEFAULT false NOT NULL;

ALTER TABLE users ADD COLUMN auth_epoch INTEGER DEFAULT '0' NOT NULL;
