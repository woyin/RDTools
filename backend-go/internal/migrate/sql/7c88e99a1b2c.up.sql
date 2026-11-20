-- Historical revision 7c88e99a1b2c; source: 7c88e99a1b2c_add_executor_capacities.py
CREATE TABLE executor_capacities (
    id UUID NOT NULL, 
    project_id UUID NOT NULL, 
    sprint_id UUID, 
    user_id UUID NOT NULL, 
    capacity_kind VARCHAR(50) NOT NULL, 
    available_hours_per_day FLOAT, 
    max_review_slots INTEGER, 
    max_concurrency INTEGER, 
    token_budget INTEGER, 
    timeout_seconds_budget INTEGER, 
    revision INTEGER DEFAULT '1' NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE, 
    FOREIGN KEY(sprint_id) REFERENCES sprints (id) ON DELETE CASCADE, 
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX ix_executor_capacities_project_id ON executor_capacities (project_id);

CREATE INDEX ix_executor_capacities_sprint_id ON executor_capacities (sprint_id);

CREATE INDEX ix_executor_capacities_user_id ON executor_capacities (user_id);
