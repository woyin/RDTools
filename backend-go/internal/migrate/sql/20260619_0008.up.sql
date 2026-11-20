-- Historical revision 20260619_0008; source: 20260619_0008_watch_vote_component.py
CREATE TABLE watches (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    user_id UUID NOT NULL, 
    entity_type VARCHAR(50) NOT NULL, 
    entity_id UUID NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_watch_user_entity UNIQUE (user_id, entity_type, entity_id), 
    FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_watches_entity_type ON watches (entity_type);

CREATE INDEX ix_watches_user_id ON watches (user_id);

CREATE INDEX ix_watches_entity_id ON watches (entity_id);

CREATE INDEX ix_watch_entity ON watches (entity_type, entity_id);

CREATE TABLE votes (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    user_id UUID NOT NULL, 
    entity_type VARCHAR(50) NOT NULL, 
    entity_id UUID NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_vote_user_entity UNIQUE (user_id, entity_type, entity_id), 
    FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_votes_user_id ON votes (user_id);

CREATE INDEX ix_votes_entity_type ON votes (entity_type);

CREATE INDEX ix_votes_entity_id ON votes (entity_id);

CREATE INDEX ix_vote_entity ON votes (entity_type, entity_id);

CREATE TABLE components (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    project_id UUID NOT NULL, 
    name VARCHAR(200) NOT NULL, 
    description TEXT, 
    lead_id UUID, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_component_project_name UNIQUE (project_id, name), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(lead_id) REFERENCES users (id)
);

CREATE INDEX ix_components_project_id ON components (project_id);

CREATE TABLE work_item_components (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    work_item_id UUID NOT NULL, 
    component_id UUID NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_wi_component UNIQUE (work_item_id, component_id), 
    FOREIGN KEY(work_item_id) REFERENCES work_items (id) ON DELETE CASCADE, 
    FOREIGN KEY(component_id) REFERENCES components (id) ON DELETE CASCADE
);

CREATE INDEX ix_work_item_components_work_item_id ON work_item_components (work_item_id);

CREATE INDEX ix_work_item_components_component_id ON work_item_components (component_id);

CREATE TABLE security_levels (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    project_id UUID NOT NULL, 
    name VARCHAR(100) NOT NULL, 
    description TEXT, 
    allowed_roles VARCHAR(200) DEFAULT 'owner,admin' NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_security_level_project_name UNIQUE (project_id, name), 
    FOREIGN KEY(project_id) REFERENCES projects (id)
);

CREATE INDEX ix_security_levels_project_id ON security_levels (project_id);

CREATE TABLE work_item_security_levels (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    work_item_id UUID NOT NULL, 
    security_level_id UUID NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_wi_security_level UNIQUE (work_item_id), 
    FOREIGN KEY(work_item_id) REFERENCES work_items (id) ON DELETE CASCADE, 
    FOREIGN KEY(security_level_id) REFERENCES security_levels (id) ON DELETE CASCADE
);

CREATE INDEX ix_work_item_security_levels_security_level_id ON work_item_security_levels (security_level_id);

CREATE INDEX ix_work_item_security_levels_work_item_id ON work_item_security_levels (work_item_id);

CREATE TABLE project_templates (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    name VARCHAR(200) NOT NULL, 
    description TEXT, 
    template_type VARCHAR(50) DEFAULT 'simple' NOT NULL, 
    icon VARCHAR(50), 
    workflow_config TEXT, 
    custom_fields_config TEXT, 
    board_config TEXT, 
    issue_types_config TEXT, 
    is_system BOOLEAN DEFAULT false NOT NULL, 
    is_active BOOLEAN DEFAULT true NOT NULL, 
    PRIMARY KEY (id), 
    UNIQUE (name)
);

CREATE INDEX ix_project_templates_template_type ON project_templates (template_type);

CREATE TABLE project_versions (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    project_id UUID NOT NULL, 
    name VARCHAR(100) NOT NULL, 
    description TEXT, 
    release_date DATE, 
    status VARCHAR(20) DEFAULT 'unreleased' NOT NULL, 
    released_by UUID, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_version_project_name UNIQUE (project_id, name), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(released_by) REFERENCES users (id)
);

CREATE INDEX ix_project_versions_project_id ON project_versions (project_id);

CREATE INDEX ix_project_versions_status ON project_versions (status);

CREATE TABLE work_item_versions (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    work_item_id UUID NOT NULL, 
    version_id UUID NOT NULL, 
    version_type VARCHAR(20) NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_wi_version UNIQUE (work_item_id, version_id, version_type), 
    FOREIGN KEY(work_item_id) REFERENCES work_items (id) ON DELETE CASCADE, 
    FOREIGN KEY(version_id) REFERENCES project_versions (id) ON DELETE CASCADE
);

CREATE INDEX ix_work_item_versions_version_id ON work_item_versions (version_id);

CREATE INDEX ix_work_item_versions_work_item_id ON work_item_versions (work_item_id);
