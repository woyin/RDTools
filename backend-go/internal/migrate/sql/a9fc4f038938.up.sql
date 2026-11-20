-- Historical revision a9fc4f038938; source: a9fc4f038938_add_api_keys_table.py
CREATE TABLE api_keys (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    name VARCHAR(255) NOT NULL, 
    key_hash VARCHAR(64) NOT NULL, 
    key_prefix VARCHAR(30) NOT NULL, 
    user_id UUID NOT NULL, 
    scope_projects TEXT DEFAULT '[]' NOT NULL, 
    scope_entities TEXT DEFAULT '[]' NOT NULL, 
    is_active BOOLEAN NOT NULL, 
    expires_at TIMESTAMP WITHOUT TIME ZONE, 
    last_used_at TIMESTAMP WITHOUT TIME ZONE, 
    PRIMARY KEY (id), 
    FOREIGN KEY(user_id) REFERENCES users (id), 
    UNIQUE (key_hash)
);
