-- Historical revision 20260713_0015; source: 20260713_0015_user_lifecycle.py
ALTER TABLE users DROP COLUMN auth_epoch;

ALTER TABLE users DROP COLUMN must_change_password;
