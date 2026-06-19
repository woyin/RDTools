import { z } from 'zod';
import { createCrudRouter } from '../../lib/crud.js';

const schema = z.object({
  project_id: z.string().uuid(),
  parent_id: z.string().uuid().nullable().optional(),
  work_item_id: z.string().uuid().nullable().optional(),
  title: z.string().min(1).max(500),
  description: z.string().nullable().optional(),
  type: z.string().default('functional'),
  priority: z.string().default('medium'),
  status: z.string().default('draft'),
  assignee_id: z.string().uuid().nullable().optional(),
  acceptance_criteria: z.string().nullable().optional(),
  notes: z.string().nullable().optional(),
  sort_order: z.number().int().default(0),
});

export const requirementsRouter = createCrudRouter({
  table: 'requirements',
  prefix: 'requirements',
  writable: ['project_id','parent_id','work_item_id','title','description','type','priority','status','assignee_id','reporter_id','acceptance_criteria','notes','sort_order'],
  filterable: ['project_id', 'status', 'assignee_id'],
  orderBy: 'sort_order ASC',
  userDefaults: ['reporter_id'],
}, schema);
