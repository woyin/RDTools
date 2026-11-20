-- Historical DDL: 20261001_0033_git_work_item_links.py
CREATE TABLE git_work_item_links (
    integration_id UUID NOT NULL, 
    project_id UUID NOT NULL, 
    work_item_id UUID NOT NULL, 
    link_type VARCHAR(30) NOT NULL, 
    external_id VARCHAR(255) NOT NULL, 
    title VARCHAR(500) NOT NULL, 
    url VARCHAR(2000), 
    branch VARCHAR(255), 
    author VARCHAR(255), 
    metadata JSON NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(integration_id) REFERENCES integrations (id) ON DELETE CASCADE, 
    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE, 
    FOREIGN KEY(work_item_id) REFERENCES work_items (id) ON DELETE CASCADE, 
    CONSTRAINT uq_git_work_item_link_external UNIQUE (integration_id, link_type, external_id, work_item_id)
);

CREATE INDEX ix_git_work_item_links_integration_id ON git_work_item_links (integration_id);

CREATE INDEX ix_git_work_item_links_project_id ON git_work_item_links (project_id);

CREATE INDEX ix_git_work_item_links_work_item_id ON git_work_item_links (work_item_id);

CREATE INDEX ix_git_work_item_links_item_created ON git_work_item_links (work_item_id, created_at);

