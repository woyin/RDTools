-- Historical revision 82912096c108; source: 82912096c108_durable_work_item_spec_operation_.py
CREATE TABLE work_item_spec_operations (
    id UUID NOT NULL, 
    work_item_id UUID NOT NULL, 
    operation_id VARCHAR(100) NOT NULL, 
    request_hash VARCHAR(64) NOT NULL, 
    response_payload JSON NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(work_item_id) REFERENCES work_items (id) ON DELETE CASCADE, 
    CONSTRAINT uq_work_item_spec_operation UNIQUE (work_item_id, operation_id)
);

CREATE INDEX ix_work_item_spec_operations_work_item_id ON work_item_spec_operations (work_item_id);
