#!/bin/sh
# Safe, isolated PostgreSQL backup/restore drill for RDTools.
#
# It seeds a synthetic dataset into a dedicated loopback drill database,
# pg_dump's it, restores it into a SEPARATE empty loopback drill database,
# and compares every table (row count + content hash) plus business invariants.
#
# Safety contract (all enforced before any write):
#   * RDPDB_DRILL_ALLOW=1 is required.
#   * Both database names must start with rdtools_drill_.
#   * Source and restore database names must differ.
#   * Any PG URL supplied must point at loopback (127.0.0.1 / localhost / ::1).
#   * Restore database must be empty unless RDPDB_DRILL_RESET_RESTORE=1.
#   * Never creates/removes Docker volumes, never touches production hosts.
#
# Usage (local pg tools):
#   RDPDB_DRILL_ALLOW=1 \
#   RDPDB_SRC_PG_URL=postgres://rdpdb:***@127.0.0.1:55432/rdtools_drill_src \
#   RDPDB_RESTORE_PG_URL=postgres://rdpdb:***@127.0.0.1:55433/rdtools_drill_restore \
#   scripts/pilot-backup-drill.sh
#
# Usage (PG running in local Docker containers, no host psql needed):
#   . /tmp/rdp.env   # isolated drill environment
#   RDPDB_DRILL_ALLOW=1 \
#   RDPDB_SRC_CONTAINER=rdpdb-pg17-src RDPDB_SRC_DB=rdtools_drill_src \
#   RDPDB_RESTORE_CONTAINER=rdpdb-pg17-restore RDPDB_RESTORE_DB=rdtools_drill_restore \
#   RDPDB_SRC_PASSWORD=... RDPDB_RESTORE_PASSWORD=... \
#   scripts/pilot-backup-drill.sh
set -eu

umask 077

env_file=
while [ $# -gt 0 ]; do
  case "$1" in
    --env-file) [ $# -ge 2 ] || { echo "usage: $0 [--env-file FILE]" >&2; exit 2; }; env_file="$2"; shift 2 ;;
    -h|--help) sed -n '2,32p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
if [ -n "$env_file" ]; then
  [ -f "$env_file" ] || { echo "env file not found: $env_file" >&2; exit 2; }
  # Source WITHOUT `set -a`: credentials stay in shell variables and are
  # handed to each command individually (PGPASSWORD in the command's own
  # environment), never exported to every child process.
  # shellcheck disable=SC1090
  . "$env_file"
fi

die() { echo "drill: $*" >&2; exit 1; }

[ "${RDPDB_DRILL_ALLOW:-}" = "1" ] || die "set RDPDB_DRILL_ALLOW=1 to confirm this is an isolated drill"

container_mode=0
if [ -n "${RDPDB_SRC_CONTAINER:-}" ] || [ -n "${RDPDB_RESTORE_CONTAINER:-}" ]; then
  container_mode=1
  [ -n "${RDPDB_SRC_CONTAINER:-}" ] || die "RDPDB_SRC_CONTAINER is required in container mode"
  [ -n "${RDPDB_RESTORE_CONTAINER:-}" ] || die "RDPDB_RESTORE_CONTAINER is required in container mode"
  # Container mode still refuses a remote Docker daemon: only the local unix
  # socket or a loopback TCP endpoint is allowed.
  case "${DOCKER_HOST:-}" in
    ""|unix://*|tcp://127.0.0.1:*|tcp://localhost:*|tcp://\[::1\]:*) ;;
    *) die "refusing non-loopback DOCKER_HOST '${DOCKER_HOST}' in container mode" ;;
  esac
  src_db="${RDPDB_SRC_DB:-}"
  dst_db="${RDPDB_RESTORE_DB:-}"
  src_user="${RDPDB_SRC_USER:-rdpdb}"
  dst_user="${RDPDB_RESTORE_USER:-rdpdb}"
  src_pw="${RDPDB_SRC_PASSWORD:-}"
  dst_pw="${RDPDB_RESTORE_PASSWORD:-}"
  [ -n "$src_pw" ] && [ -n "$dst_pw" ] || die "RDPDB_SRC_PASSWORD and RDPDB_RESTORE_PASSWORD are required in container mode"
else
  src_url="${RDPDB_SRC_PG_URL:-}"
  dst_url="${RDPDB_RESTORE_PG_URL:-}"
  [ -n "$src_url" ] && [ -n "$dst_url" ] || die "set RDPDB_SRC_PG_URL and RDPDB_RESTORE_PG_URL (or container mode variables)"
  src_db=$(printf '%s' "$src_url" | sed -E 's#^[a-z]+://[^/]*/([^?]*).*#\1#')
  dst_db=$(printf '%s' "$dst_url" | sed -E 's#^[a-z]+://[^/]*/([^?]*).*#\1#')
fi

# Never let credentials inherited from the caller's environment reach unrelated
# child processes. We keep only the non-secret values and pass passwords to
# psql/pg_dump/pg_restore explicitly.
unset RDPDB_SRC_PASSWORD RDPDB_RESTORE_PASSWORD \
      RDPDB_PG_SRC_PASSWORD RDPDB_PG_RESTORE_PASSWORD RDPDB_REDIS_PASSWORD \
      RDPDB_REDIS_URL RDPDB_SRC_PG_URL RDPDB_RESTORE_PG_URL \
      RDTOOLS_DATABASE__URL RDTOOLS_TEST_DATABASE_URL \
      RDTOOLS_TEST_REDIS_URL RDTOOLS_EVENTS__REDIS_URL \
      E2E_DATABASE_URL E2E_REDIS_URL || true

case "$src_db" in rdtools_drill_*) ;; *) die "source database must be named rdtools_drill_*, got '$src_db'" ;; esac
case "$dst_db" in rdtools_drill_*) ;; *) die "restore database must be named rdtools_drill_*, got '$dst_db'" ;; esac
[ "$src_db" != "$dst_db" ] || die "source and restore databases must differ"

for u in "${src_url:-}" "${dst_url:-}"; do
  [ -n "$u" ] || continue
  if ! printf '%s' "$u" | grep -Eq '^[a-z]+://[^@/]*@(127\.0\.0\.1|localhost|\[::1\])(:|/|$)'; then
    die "refusing non-loopback PostgreSQL URL (only 127.0.0.1/localhost/::1 are allowed)"
  fi
done

workdir="${RDPDB_DRILL_WORKDIR:-$(mktemp -d "${TMPDIR:-/tmp}/rdpdb-drill.XXXXXX")}"
mkdir -p "$workdir"
chmod 700 "$workdir" 2>/dev/null || true
report="${RDPDB_DRILL_REPORT:-/tmp/rdpdb-backup-drill-report.txt}"
: > "$report"
chmod 600 "$report" 2>/dev/null || true

log() { printf '%s\n' "$*" | tee -a "$report"; }

# Strip the password from a PostgreSQL URL so it never appears in argv.
strip_url_pw() { printf '%s' "$1" | sed -E 's#^([a-z]+://[^/@:]*):[^@/]*@#\1@#'; }
url_pw() { printf '%s' "$1" | sed -E 's#^[a-z]+://[^/@:]*:([^@/]*)@.*#\1#'; }
src_url_safe=$(strip_url_pw "${src_url:-}")
dst_url_safe=$(strip_url_pw "${dst_url:-}")
src_url_pw=$(url_pw "${src_url:-}")
dst_url_pw=$(url_pw "${dst_url:-}")

# SQL helpers: copy a SQL file into the container (or use it directly) and run psql.
# Passwords are passed via the command's own environment (PGPASSWORD), never on
# the command line: `docker exec -e PGPASSWORD` inherits the client's value,
# and `PGPASSWORD=... psql` keeps it out of psql's argv.
if [ "$container_mode" = "1" ]; then
  src_psql() {
    docker cp "$1" "$RDPDB_SRC_CONTAINER:/tmp/rdpdb-drill-$$.sql" >/dev/null
    PGPASSWORD="$src_pw" docker exec -e PGPASSWORD "$RDPDB_SRC_CONTAINER" \
      psql -v ON_ERROR_STOP=1 -At -U "$src_user" -d "$src_db" -f "/tmp/rdpdb-drill-$$.sql"
  }
  dst_psql() {
    docker cp "$1" "$RDPDB_RESTORE_CONTAINER:/tmp/rdpdb-drill-$$.sql" >/dev/null
    PGPASSWORD="$dst_pw" docker exec -e PGPASSWORD "$RDPDB_RESTORE_CONTAINER" \
      psql -v ON_ERROR_STOP=1 -At -U "$dst_user" -d "$dst_db" -f "/tmp/rdpdb-drill-$$.sql"
  }
  src_pg_dump() {
    PGPASSWORD="$src_pw" docker exec -e PGPASSWORD "$RDPDB_SRC_CONTAINER" \
      pg_dump -U "$src_user" -d "$src_db" -Fc -f "/tmp/rdpdb-drill-$$.dump"
    docker cp "$RDPDB_SRC_CONTAINER:/tmp/rdpdb-drill-$$.dump" "$1" >/dev/null
  }
  dst_pg_restore() {
    docker cp "$1" "$RDPDB_RESTORE_CONTAINER:/tmp/rdpdb-drill-$$.dump" >/dev/null
    PGPASSWORD="$dst_pw" docker exec -e PGPASSWORD "$RDPDB_RESTORE_CONTAINER" \
      pg_restore -U "$dst_user" -d "$dst_db" --no-owner --no-privileges --exit-on-error "/tmp/rdpdb-drill-$$.dump"
  }
else
  src_psql() {
    if [ -n "$src_url_pw" ]; then PGPASSWORD="$src_url_pw" psql -v ON_ERROR_STOP=1 -At "$src_url_safe" -f "$1";
    else psql -v ON_ERROR_STOP=1 -At "$src_url_safe" -f "$1"; fi
  }
  dst_psql() {
    if [ -n "$dst_url_pw" ]; then PGPASSWORD="$dst_url_pw" psql -v ON_ERROR_STOP=1 -At "$dst_url_safe" -f "$1";
    else psql -v ON_ERROR_STOP=1 -At "$dst_url_safe" -f "$1"; fi
  }
  src_pg_dump() {
    if [ -n "$src_url_pw" ]; then PGPASSWORD="$src_url_pw" pg_dump "$src_url_safe" -Fc -f "$1";
    else pg_dump "$src_url_safe" -Fc -f "$1"; fi
  }
  dst_pg_restore() {
    if [ -n "$dst_url_pw" ]; then PGPASSWORD="$dst_url_pw" pg_restore "$dst_url_safe" --no-owner --no-privileges --exit-on-error "$1";
    else pg_restore "$dst_url_safe" --no-owner --no-privileges --exit-on-error "$1"; fi
  }
fi

# --- 1. Verify source schema exists and restore target is empty -------------
cat > "$workdir/precheck.sql" <<'SQL'
SELECT count(*) FROM information_schema.tables
 WHERE table_schema='public' AND table_type='BASE TABLE' AND table_name IN ('organizations','users','work_items','time_logs','ai_usage_records');
SQL
tables=$(src_psql "$workdir/precheck.sql" | tr -d ' ')
[ "$tables" = "5" ] || die "source database lacks the RDTools schema; run cmd/migrate up first (found $tables/5 core tables)"

cat > "$workdir/restore-empty.sql" <<'SQL'
SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE';
SQL
dst_tables=$(dst_psql "$workdir/restore-empty.sql" | tr -d ' ')
if [ "$dst_tables" != "0" ] && [ "${RDPDB_DRILL_RESET_RESTORE:-0}" != "1" ]; then
  die "restore database $dst_db is not empty ($dst_tables tables); use a fresh rdtools_drill_* database"
fi
if [ "$dst_tables" != "0" ]; then
  cat > "$workdir/drop-restore.sql" <<'SQL'
DO $$ DECLARE r record; BEGIN
  FOR r IN SELECT tablename FROM pg_tables WHERE schemaname='public' LOOP
    EXECUTE format('DROP TABLE IF EXISTS public.%I CASCADE', r.tablename);
  END LOOP;
END $$;
SQL
  dst_psql "$workdir/drop-restore.sql" >/dev/null
fi

# --- 2. Seed deterministic synthetic data (idempotent for these fixed IDs) ---
cat > "$workdir/seed.sql" <<'SQL'
BEGIN;
DELETE FROM integrations WHERE id IN ('d0000000-0000-0000-0000-000000000001');
DELETE FROM audit_logs WHERE id IN ('c0000000-0000-0000-0000-000000000001');
DELETE FROM releases WHERE id IN ('b0000000-0000-0000-0000-000000000001');
DELETE FROM review_records WHERE id IN ('a0000000-0000-0000-0000-000000000001');
DELETE FROM metrics_daily WHERE id IN ('90000000-0000-0000-0000-000000000001','90000000-0000-0000-0000-000000000002');
DELETE FROM ai_usage_records WHERE id IN ('80000000-0000-0000-0000-000000000001','80000000-0000-0000-0000-000000000002');
DELETE FROM time_logs WHERE id IN ('70000000-0000-0000-0000-000000000001','70000000-0000-0000-0000-000000000002','70000000-0000-0000-0000-000000000003');
DELETE FROM sprint_items WHERE id IN ('51000000-0000-0000-0000-000000000001','51000000-0000-0000-0000-000000000002','51000000-0000-0000-0000-000000000003','51000000-0000-0000-0000-000000000004');
DELETE FROM work_items WHERE id IN ('60000000-0000-0000-0000-000000000001','60000000-0000-0000-0000-000000000002','60000000-0000-0000-0000-000000000003','60000000-0000-0000-0000-000000000004');
DELETE FROM sprints WHERE id IN ('50000000-0000-0000-0000-000000000001','50000000-0000-0000-0000-000000000002');
DELETE FROM project_members WHERE id IN ('41000000-0000-0000-0000-000000000001','41000000-0000-0000-0000-000000000002');
DELETE FROM projects WHERE id IN ('40000000-0000-0000-0000-000000000001');
DELETE FROM team_members WHERE id IN ('31000000-0000-0000-0000-000000000001','31000000-0000-0000-0000-000000000002');
DELETE FROM teams WHERE id IN ('30000000-0000-0000-0000-000000000001');
DELETE FROM users WHERE id IN ('20000000-0000-0000-0000-000000000001','20000000-0000-0000-0000-000000000002');
DELETE FROM organizations WHERE id IN ('10000000-0000-0000-0000-000000000001');

INSERT INTO organizations(id,slug,name,isolation_mode,scim_enabled) VALUES
 ('10000000-0000-0000-0000-000000000001','synth-org','Synthetic Drill Org','shared',false);
INSERT INTO users(id,username,email,hashed_password,full_name,is_active,role,user_kind,organization_id) VALUES
 ('20000000-0000-0000-0000-000000000001','synth-alice','synth-alice@example.invalid','x','Synthetic Alice',true,'admin','human','10000000-0000-0000-0000-000000000001'),
 ('20000000-0000-0000-0000-000000000002','synth-bob','synth-bob@example.invalid','x','Synthetic Bob',true,'member','human','10000000-0000-0000-0000-000000000001');
INSERT INTO teams(id,name,key,status,description) VALUES
 ('30000000-0000-0000-0000-000000000001','Synthetic Team','SYN','active','Drill team');
INSERT INTO team_members(id,team_id,user_id,role) VALUES
 ('31000000-0000-0000-0000-000000000001','30000000-0000-0000-0000-000000000001','20000000-0000-0000-0000-000000000001','lead'),
 ('31000000-0000-0000-0000-000000000002','30000000-0000-0000-0000-000000000001','20000000-0000-0000-0000-000000000002','member');
INSERT INTO projects(id,name,key,description,status,owner_id,next_work_item_number,organization_id) VALUES
 ('40000000-0000-0000-0000-000000000001','Synthetic Project','SYN','Drill project','active','20000000-0000-0000-0000-000000000001',5,'10000000-0000-0000-0000-000000000001');
INSERT INTO project_members(id,project_id,user_id,role) VALUES
 ('41000000-0000-0000-0000-000000000001','40000000-0000-0000-0000-000000000001','20000000-0000-0000-0000-000000000001','owner'),
 ('41000000-0000-0000-0000-000000000002','40000000-0000-0000-0000-000000000001','20000000-0000-0000-0000-000000000002','member');
INSERT INTO sprints(id,project_id,name,goal,status,start_date,end_date) VALUES
 ('50000000-0000-0000-0000-000000000001','40000000-0000-0000-0000-000000000001','Sprint 1','Drill sprint 1','active','2026-12-01','2026-12-14'),
 ('50000000-0000-0000-0000-000000000002','40000000-0000-0000-0000-000000000001','Sprint 2','Drill sprint 2','planned','2026-12-15','2026-12-28');
INSERT INTO work_items(id,project_id,team_id,title,type,status,priority,owner_id,reporter_id,number,story_points,clarification_questions) VALUES
 ('60000000-0000-0000-0000-000000000001','40000000-0000-0000-0000-000000000001','30000000-0000-0000-0000-000000000001','Drill story 1','story','done','high','20000000-0000-0000-0000-000000000001','20000000-0000-0000-0000-000000000002',1,3,'[]'),
 ('60000000-0000-0000-0000-000000000002','40000000-0000-0000-0000-000000000001','30000000-0000-0000-0000-000000000001','Drill story 2','story','in_progress','medium','20000000-0000-0000-0000-000000000002','20000000-0000-0000-0000-000000000001',2,5,'[]'),
 ('60000000-0000-0000-0000-000000000003','40000000-0000-0000-0000-000000000001','30000000-0000-0000-0000-000000000001','Drill bug 3','bug','todo','low','20000000-0000-0000-0000-000000000001','20000000-0000-0000-0000-000000000001',3,2,'[]'),
 ('60000000-0000-0000-0000-000000000004','40000000-0000-0000-0000-000000000001','30000000-0000-0000-0000-000000000001','Drill task 4','task','blocked','urgent','20000000-0000-0000-0000-000000000002','20000000-0000-0000-0000-000000000002',4,8,'[]');
INSERT INTO sprint_items(id,sprint_id,work_item_id) VALUES
 ('51000000-0000-0000-0000-000000000001','50000000-0000-0000-0000-000000000001','60000000-0000-0000-0000-000000000001'),
 ('51000000-0000-0000-0000-000000000002','50000000-0000-0000-0000-000000000001','60000000-0000-0000-0000-000000000002'),
 ('51000000-0000-0000-0000-000000000003','50000000-0000-0000-0000-000000000001','60000000-0000-0000-0000-000000000003'),
 ('51000000-0000-0000-0000-000000000004','50000000-0000-0000-0000-000000000002','60000000-0000-0000-0000-000000000004');
INSERT INTO time_logs(id,work_item_id,user_id,hours,logged_date,description,activity_type) VALUES
 ('70000000-0000-0000-0000-000000000001','60000000-0000-0000-0000-000000000001','20000000-0000-0000-0000-000000000001',4.0,'2026-12-02','Drill work A','development'),
 ('70000000-0000-0000-0000-000000000002','60000000-0000-0000-0000-000000000001','20000000-0000-0000-0000-000000000002',3.5,'2026-12-03','Drill work B','review'),
 ('70000000-0000-0000-0000-000000000003','60000000-0000-0000-0000-000000000002','20000000-0000-0000-0000-000000000002',3.0,'2026-12-04','Drill work C','development');
INSERT INTO ai_usage_records(id,call_id,project_id,user_id,work_item_id,task_type,provider,model,prompt_tokens,completion_tokens,total_tokens,cost_usd,measurement_status,created_at) VALUES
 ('80000000-0000-0000-0000-000000000001','synth-call-1','40000000-0000-0000-0000-000000000001','20000000-0000-0000-0000-000000000001','60000000-0000-0000-0000-000000000001','draft','synthetic','synthetic-model',700,500,1200,0.7500,'measured','2026-12-02T10:00:00Z'),
 ('80000000-0000-0000-0000-000000000002','synth-call-2','40000000-0000-0000-0000-000000000001','20000000-0000-0000-0000-000000000002','60000000-0000-0000-0000-000000000002','draft','synthetic','synthetic-model',500,300,800,0.4845,'measured','2026-12-03T10:00:00Z');
INSERT INTO metrics_daily(id,date,project_id,team_id,metric_name,p50,p90,avg,count) VALUES
 ('90000000-0000-0000-0000-000000000001','2026-12-02','40000000-0000-0000-0000-000000000001','30000000-0000-0000-0000-000000000001','cycle_time',1.5,2.5,1.6,3),
 ('90000000-0000-0000-0000-000000000002','2026-12-03','40000000-0000-0000-0000-000000000001','30000000-0000-0000-0000-000000000001','throughput',NULL,NULL,2.0,2);
INSERT INTO review_records(id,project_id,snapshot_ref,prompt_version,review_status,findings) VALUES
 ('a0000000-0000-0000-0000-000000000001','40000000-0000-0000-0000-000000000001','synth-snap-1','v1','completed','[]');
INSERT INTO releases(id,project_id,name,version,status,owner_id) VALUES
 ('b0000000-0000-0000-0000-000000000001','40000000-0000-0000-0000-000000000001','Synthetic Release','v0.0.1-drill','released','20000000-0000-0000-0000-000000000001');
INSERT INTO audit_logs(id,user_id,action,entity_type,entity_id,changes,actor_type) VALUES
 ('c0000000-0000-0000-0000-000000000001','20000000-0000-0000-0000-000000000001','drill.seed','project','40000000-0000-0000-0000-000000000001','{}','user');
INSERT INTO integrations(id,project_id,integration_type,name,enabled,webhook_token) VALUES
 ('d0000000-0000-0000-0000-000000000001','40000000-0000-0000-0000-000000000001','github','Synthetic GitHub',false,'synth-token');
COMMIT;
SQL
src_psql "$workdir/seed.sql" >/dev/null
log "seed=ok db=$src_db"

# --- 3. Dump, restore, compare ---------------------------------------------
dump="$workdir/rdp-drill.dump"
src_pg_dump "$dump"
dump_bytes=$(wc -c < "$dump" | tr -d ' ')
dump_sha=$( (shasum -a 256 "$dump" 2>/dev/null || sha256sum "$dump") | awk '{print $1}')
log "dump=ok bytes=$dump_bytes sha256=$dump_sha"

dst_pg_restore "$dump"
log "restore=ok db=$dst_db"

cat > "$workdir/compare.sql" <<'SQL'
SELECT format('SELECT %L AS tbl, (SELECT count(*) FROM public.%I) AS n, (SELECT md5(coalesce(string_agg(x::text, ''|'' ORDER BY x::text),'''')) FROM public.%I x) AS md5', table_name, table_name, table_name)
  FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE' ORDER BY table_name \gexec
SQL
cat > "$workdir/biz.sql" <<'SQL'
SELECT 'work_items_total' k, count(*)::text v FROM work_items
UNION ALL SELECT 'work_items_story_points', sum(story_points)::text FROM work_items
UNION ALL SELECT 'work_items_by_status', string_agg(status||'='||c,',' ORDER BY status) FROM (SELECT status,count(*) c FROM work_items GROUP BY status) s
UNION ALL SELECT 'sprint_items_join', count(*)::text FROM sprint_items si JOIN sprints s ON s.id=si.sprint_id JOIN work_items w ON w.id=si.work_item_id
UNION ALL SELECT 'orphan_work_items', count(*)::text FROM work_items w LEFT JOIN projects p ON p.id=w.project_id LEFT JOIN organizations o ON o.id=p.organization_id WHERE p.id IS NULL OR o.id IS NULL
UNION ALL SELECT 'project_members_join_users', count(*)::text FROM project_members pm JOIN users u ON u.id=pm.user_id JOIN projects p ON p.id=pm.project_id
UNION ALL SELECT 'time_logs_hours', round(sum(hours)::numeric,2)::text FROM time_logs
UNION ALL SELECT 'time_logs_join', count(*)::text FROM time_logs t JOIN work_items w ON w.id=t.work_item_id JOIN users u ON u.id=t.user_id
UNION ALL SELECT 'ai_cost_usd', round(sum(cost_usd)::numeric,4)::text FROM ai_usage_records
UNION ALL SELECT 'ai_total_tokens', sum(total_tokens)::text FROM ai_usage_records
UNION ALL SELECT 'ai_records_join', count(*)::text FROM ai_usage_records a JOIN projects p ON p.id=a.project_id JOIN users u ON u.id=a.user_id JOIN work_items w ON w.id=a.work_item_id
UNION ALL SELECT 'metrics_daily_rows_avg', count(*)||'/'||round(sum(avg)::numeric,2) FROM metrics_daily
UNION ALL SELECT 'org_users', count(*)::text FROM users WHERE organization_id='10000000-0000-0000-0000-000000000001'
UNION ALL SELECT 'review_records', count(*)::text FROM review_records
UNION ALL SELECT 'releases', count(*)::text FROM releases
UNION ALL SELECT 'audit_logs', count(*)::text FROM audit_logs
UNION ALL SELECT 'integrations', count(*)::text FROM integrations;
SQL

src_psql "$workdir/compare.sql" > "$workdir/tables-src.txt"
dst_psql "$workdir/compare.sql" > "$workdir/tables-dst.txt"
if ! diff -u "$workdir/tables-src.txt" "$workdir/tables-dst.txt" > "$workdir/tables.diff"; then
  cat "$workdir/tables.diff" >> "$report"
  die "table row-count/content-hash mismatch (see $report)"
fi
tables_compared=$(wc -l < "$workdir/tables-src.txt" | tr -d ' ')
log "tables_compared=$tables_compared content_hash=match"

src_psql "$workdir/biz.sql" > "$workdir/biz-src.txt"
dst_psql "$workdir/biz.sql" > "$workdir/biz-dst.txt"
if ! diff -u "$workdir/biz-src.txt" "$workdir/biz-dst.txt" > "$workdir/biz.diff"; then
  cat "$workdir/biz.diff" >> "$report"
  die "business-consistency mismatch (see $report)"
fi
expected=$(cat <<'EXP'
work_items_total|4
work_items_story_points|18
work_items_by_status|blocked=1,done=1,in_progress=1,todo=1
sprint_items_join|4
orphan_work_items|0
project_members_join_users|2
time_logs_hours|10.50
time_logs_join|3
ai_cost_usd|1.2345
ai_total_tokens|2000
ai_records_join|2
metrics_daily_rows_avg|2/3.60
org_users|2
review_records|1
releases|1
audit_logs|1
integrations|1
EXP
)
if [ "$(cat "$workdir/biz-src.txt")" != "$expected" ]; then
  printf '%s\n' "--- expected ---" "$expected" "--- actual ---" >> "$report"
  cat "$workdir/biz-src.txt" >> "$report"
  die "seeded synthetic dataset differs from expected invariants (is the drill database shared with other data?)"
fi
log "business_invariants=match ($(wc -l < "$workdir/biz-src.txt" | tr -d ' ') checks)"
log "RESULT=PASS db=$src_db -> $dst_db dump_bytes=$dump_bytes tables=$tables_compared"
log "report=$report"
