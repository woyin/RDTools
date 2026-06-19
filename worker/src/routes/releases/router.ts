import { z } from 'zod';
import { createCrudRouter } from '../../lib/crud.js';

const schema = z.object({
  project_id: z.string().uuid(),
  name: z.string().min(1).max(255),
  version: z.string().min(1).max(80),
  description: z.string().nullable().optional(),
  status: z.string().default('planning'),
  target_date: z.number().int().nullable().optional(),
  released_at: z.number().int().nullable().optional(),
  owner_id: z.string().uuid().nullable().optional(),
  release_notes: z.string().nullable().optional(),
  risk_summary: z.string().nullable().optional(),
});

export const releasesRouter = createCrudRouter({
  table: 'releases',
  prefix: 'releases',
  writable: ['project_id','name','version','description','status','target_date','released_at','owner_id','release_notes','risk_summary'],
  filterable: ['project_id', 'status'],
}, schema);
