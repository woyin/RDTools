-- Historical revision 20260501_0001; source: 20260501_0001_baseline_schema.py
CREATE TABLE users (
    username VARCHAR(100) NOT NULL, 
    email VARCHAR(255) NOT NULL, 
    hashed_password VARCHAR(255), 
    full_name VARCHAR(255), 
    is_active BOOLEAN NOT NULL, 
    role VARCHAR(50) NOT NULL, 
    external_id VARCHAR(255), 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    UNIQUE (external_id)
);

CREATE UNIQUE INDEX ix_users_email ON users (email);

CREATE UNIQUE INDEX ix_users_username ON users (username);

CREATE TABLE projects (
    name VARCHAR(255) NOT NULL, 
    key VARCHAR(20) NOT NULL, 
    description TEXT, 
    status VARCHAR(50) NOT NULL, 
    owner_id UUID NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(owner_id) REFERENCES users (id)
);

CREATE UNIQUE INDEX ix_projects_key ON projects (key);

CREATE TABLE comments (
    entity_type VARCHAR(50) NOT NULL, 
    entity_id UUID NOT NULL, 
    author_id UUID NOT NULL, 
    content TEXT NOT NULL, 
    parent_id UUID, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(author_id) REFERENCES users (id), 
    FOREIGN KEY(parent_id) REFERENCES comments (id)
);

CREATE INDEX ix_comments_entity_id ON comments (entity_id);

CREATE INDEX ix_comments_entity_type ON comments (entity_type);

CREATE TABLE requirements (
    project_id UUID NOT NULL, 
    parent_id UUID, 
    title VARCHAR(500) NOT NULL, 
    description TEXT, 
    type VARCHAR(50) NOT NULL, 
    priority VARCHAR(50) NOT NULL, 
    status VARCHAR(50) NOT NULL, 
    assignee_id UUID, 
    reporter_id UUID NOT NULL, 
    acceptance_criteria TEXT, 
    notes TEXT, 
    sort_order INTEGER NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(parent_id) REFERENCES requirements (id), 
    FOREIGN KEY(assignee_id) REFERENCES users (id), 
    FOREIGN KEY(reporter_id) REFERENCES users (id)
);

CREATE TABLE sprints (
    project_id UUID NOT NULL, 
    name VARCHAR(255) NOT NULL, 
    goal TEXT, 
    status VARCHAR(50) NOT NULL, 
    start_date DATE, 
    end_date DATE, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id)
);

CREATE TABLE wiki_spaces (
    project_id UUID NOT NULL, 
    name VARCHAR(255) NOT NULL, 
    description TEXT, 
    icon VARCHAR(50), 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id)
);

CREATE TABLE activity_logs (
    project_id UUID, 
    user_id UUID NOT NULL, 
    action VARCHAR(50) NOT NULL, 
    entity_type VARCHAR(50) NOT NULL, 
    entity_id UUID NOT NULL, 
    entity_title VARCHAR(500) NOT NULL, 
    details TEXT, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_activity_logs_project_id ON activity_logs (project_id);

CREATE TABLE project_members (
    project_id UUID NOT NULL, 
    user_id UUID NOT NULL, 
    role VARCHAR(50) NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(user_id) REFERENCES users (id), 
    CONSTRAINT uq_project_member UNIQUE (project_id, user_id)
);

CREATE INDEX ix_project_members_project_id ON project_members (project_id);

CREATE INDEX ix_project_members_user_id ON project_members (user_id);

CREATE TABLE repositories (
    project_id UUID NOT NULL, 
    name VARCHAR(255) NOT NULL, 
    url VARCHAR(500) NOT NULL, 
    description TEXT, 
    default_branch VARCHAR(100) NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id)
);

CREATE INDEX ix_repositories_project_id ON repositories (project_id);

CREATE TABLE sprint_items (
    sprint_id UUID NOT NULL, 
    requirement_id UUID, 
    item_type VARCHAR(50) NOT NULL, 
    title VARCHAR(500) NOT NULL, 
    description TEXT, 
    status VARCHAR(50) NOT NULL, 
    assignee_id UUID, 
    story_points INTEGER, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(sprint_id) REFERENCES sprints (id), 
    FOREIGN KEY(requirement_id) REFERENCES requirements (id), 
    FOREIGN KEY(assignee_id) REFERENCES users (id)
);

CREATE TABLE test_cases (
    project_id UUID NOT NULL, 
    requirement_id UUID, 
    title VARCHAR(500) NOT NULL, 
    description TEXT, 
    preconditions TEXT, 
    steps TEXT, 
    expected_result TEXT, 
    priority VARCHAR(50) NOT NULL, 
    status VARCHAR(50) NOT NULL, 
    type VARCHAR(50) NOT NULL, 
    assignee_id UUID, 
    ai_generated BOOLEAN NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(requirement_id) REFERENCES requirements (id), 
    FOREIGN KEY(assignee_id) REFERENCES users (id)
);

CREATE TABLE wiki_pages (
    space_id UUID NOT NULL, 
    parent_id UUID, 
    title VARCHAR(500) NOT NULL, 
    content TEXT, 
    author_id UUID NOT NULL, 
    sort_order INTEGER NOT NULL, 
    is_archived BOOLEAN NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(space_id) REFERENCES wiki_spaces (id), 
    FOREIGN KEY(parent_id) REFERENCES wiki_pages (id), 
    FOREIGN KEY(author_id) REFERENCES users (id)
);

CREATE TABLE wiki_comments (
    page_id UUID NOT NULL, 
    author_id UUID NOT NULL, 
    content TEXT NOT NULL, 
    parent_id UUID, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(page_id) REFERENCES wiki_pages (id), 
    FOREIGN KEY(author_id) REFERENCES users (id), 
    FOREIGN KEY(parent_id) REFERENCES wiki_comments (id)
);

CREATE TABLE wiki_page_versions (
    page_id UUID NOT NULL, 
    content TEXT NOT NULL, 
    version_number INTEGER NOT NULL, 
    edited_by UUID NOT NULL, 
    edit_summary VARCHAR(500), 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(page_id) REFERENCES wiki_pages (id), 
    FOREIGN KEY(edited_by) REFERENCES users (id)
);

CREATE TABLE notification_channels (
    project_id UUID NOT NULL, 
    name VARCHAR(255) NOT NULL, 
    channel_type VARCHAR(50) NOT NULL, 
    target TEXT, 
    is_active BOOLEAN NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_notification_channel_type CHECK (channel_type in ('in_app', 'webhook', 'email', 'slack')), 
    CONSTRAINT ck_notification_channel_target_required CHECK (channel_type = 'in_app' or (target is not null and length(trim(target)) > 0)), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    CONSTRAINT uq_notification_channel_project_name UNIQUE (project_id, name)
);

CREATE INDEX ix_notification_channels_project_id ON notification_channels (project_id);

CREATE INDEX ix_notification_channels_project_active ON notification_channels (project_id, is_active);

CREATE TABLE workflow_transitions (
    project_id UUID, 
    entity_type VARCHAR(50) NOT NULL, 
    name VARCHAR(255) NOT NULL, 
    from_status VARCHAR(80) NOT NULL, 
    to_status VARCHAR(80) NOT NULL, 
    role_required VARCHAR(50), 
    guard_description TEXT, 
    automation_hint TEXT, 
    sort_order INTEGER NOT NULL, 
    is_active BOOLEAN NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    CONSTRAINT uq_workflow_transition UNIQUE (project_id, entity_type, from_status, to_status)
);

CREATE INDEX ix_workflow_transitions_project_id ON workflow_transitions (project_id);

CREATE TABLE releases (
    project_id UUID NOT NULL, 
    name VARCHAR(255) NOT NULL, 
    version VARCHAR(80) NOT NULL, 
    description TEXT, 
    status VARCHAR(50) NOT NULL, 
    target_date DATE, 
    released_at TIMESTAMP WITHOUT TIME ZONE, 
    owner_id UUID, 
    release_notes TEXT, 
    risk_summary TEXT, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(owner_id) REFERENCES users (id)
);

CREATE INDEX ix_releases_project_id ON releases (project_id);

CREATE TABLE issues (
    project_id UUID NOT NULL, 
    issue_key VARCHAR(80) NOT NULL, 
    issue_type VARCHAR(50) NOT NULL, 
    summary VARCHAR(500) NOT NULL, 
    description TEXT, 
    status VARCHAR(50) NOT NULL, 
    priority VARCHAR(50) NOT NULL, 
    severity VARCHAR(50), 
    labels TEXT, 
    environment TEXT, 
    reproduction_steps TEXT, 
    acceptance_criteria TEXT, 
    story_points INTEGER, 
    due_date DATE, 
    ai_triage TEXT, 
    requirement_id UUID, 
    sprint_id UUID, 
    test_case_id UUID, 
    release_id UUID, 
    assignee_id UUID, 
    reporter_id UUID NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(requirement_id) REFERENCES requirements (id), 
    FOREIGN KEY(sprint_id) REFERENCES sprints (id), 
    FOREIGN KEY(test_case_id) REFERENCES test_cases (id), 
    FOREIGN KEY(release_id) REFERENCES releases (id), 
    FOREIGN KEY(assignee_id) REFERENCES users (id), 
    FOREIGN KEY(reporter_id) REFERENCES users (id)
);

CREATE INDEX ix_issues_project_id ON issues (project_id);

CREATE UNIQUE INDEX ix_issues_issue_key ON issues (issue_key);

CREATE INDEX ix_issues_status ON issues (status);

CREATE TABLE approval_requests (
    project_id UUID NOT NULL, 
    entity_type VARCHAR(50) NOT NULL, 
    entity_id UUID, 
    title VARCHAR(500) NOT NULL, 
    description TEXT, 
    status VARCHAR(50) NOT NULL, 
    requester_id UUID NOT NULL, 
    approver_id UUID, 
    decision_notes TEXT, 
    decided_at TIMESTAMP WITHOUT TIME ZONE, 
    ai_review TEXT, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(requester_id) REFERENCES users (id), 
    FOREIGN KEY(approver_id) REFERENCES users (id)
);

CREATE INDEX ix_approval_requests_project_id ON approval_requests (project_id);

CREATE INDEX ix_approval_requests_requester_id ON approval_requests (requester_id);

CREATE INDEX ix_approval_requests_approver_id ON approval_requests (approver_id);

CREATE TABLE notifications (
    project_id UUID NOT NULL, 
    channel_id UUID, 
    recipient_id UUID, 
    title VARCHAR(500) NOT NULL, 
    message TEXT NOT NULL, 
    status VARCHAR(50) NOT NULL, 
    provider_response TEXT, 
    sent_at TIMESTAMP WITHOUT TIME ZONE, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_notification_status CHECK (status in ('pending', 'sent', 'failed')), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(channel_id) REFERENCES notification_channels (id), 
    FOREIGN KEY(recipient_id) REFERENCES users (id)
);

CREATE INDEX ix_notifications_project_id ON notifications (project_id);
