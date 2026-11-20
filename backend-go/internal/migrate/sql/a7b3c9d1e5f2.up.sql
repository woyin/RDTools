-- Historical revision a7b3c9d1e5f2; source: a7b3c9d1e5f2_add_executable_specs.py
CREATE TABLE executable_specs (
    id UUID NOT NULL, 
    work_item_id UUID NOT NULL, 
    rule_id UUID NOT NULL, 
    given_clause VARCHAR(500) NOT NULL, 
    when_clause VARCHAR(500) NOT NULL, 
    then_clause VARCHAR(500) NOT NULL, 
    assertion_type VARCHAR(50) NOT NULL, 
    assertion_payload JSON, 
    auto_verifiable BOOLEAN DEFAULT false NOT NULL, 
    status VARCHAR(20) DEFAULT 'unverified' NOT NULL, 
    last_verified_at TIMESTAMP WITHOUT TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(work_item_id) REFERENCES work_items (id) ON DELETE CASCADE
);

CREATE INDEX ix_executable_specs_work_item ON executable_specs (work_item_id, created_at);

CREATE UNIQUE INDEX uq_executable_specs_rule_id ON executable_specs (rule_id);
