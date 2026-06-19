import { z } from 'zod';
import { createCrudRouter } from '../../lib/crud.js';

const schema = z.object({
  project_id: z.string().uuid(),
  issue_key: z.string().min(1).max(80),
  issue_type: z.string().default('task'),
  summary: z.string().min(1).max(500),
  description: z.string().nullable().optional(),
  status: z.string().default('open'),
  priority: z.string().default('medium'),
  severity: z.string().nullable().optional(),
  labels: z.string().nullable().optional(),
  environment: z.string().nullable().optional(),
  reproduction_steps: z.string().nullable().optional(),
  acceptance_criteria: z.string().nullable().optional(),
  story_points: z.number().int().nullable().optional(),
  due_date: z.number().int().nullable().optional(),
  assignee_id: z.string().uuid().nullable().optional(),
  requirement_id: z.string().uuid().nullable().optional(),
  sprint_id: z.string().uuid().nullable().optional(),
  release_id: z.string().uuid().nullable().optional(),
});

export const issuesRouter = createCrudRouter({
  table: 'issues',
  prefix: 'issues',
  writable: ['project_id','issue_key','issue_type','summary','description','status','priority','severity','labels','environment','reproduction_steps','acceptance_criteria','story_points','due_date','assignee_id','requirement_id','sprint_id','release_id','reporter_id'],
  filterable: ['project_id', 'status', 'priority', 'assignee_id'],
  userDefaults: ['reporter_id'],
}, schema);
