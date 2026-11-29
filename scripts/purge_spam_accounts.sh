#!/usr/bin/env bash
# Purge spam signups: accounts that never verified their email and own nothing.
#
# A user is purged only if ALL of these hold:
#   - email_verified_at IS NULL and is_site_admin is false
#   - no league_memberships, no leagues created, no ledger events created/voided
#   - no players linked to the account
#
# Usage (on the server, with DATABASE_URL set to the production Postgres URL):
#   ./purge_spam_accounts.sh              # preview only, changes nothing
#   ./purge_spam_accounts.sh --delete     # pg_dump backup, then delete in one transaction
set -euo pipefail

: "${DATABASE_URL:?Set DATABASE_URL to the production PostgreSQL URL}"
# psql/pg_dump do not understand SQLAlchemy driver suffixes like postgresql+psycopg://
PGURL="${DATABASE_URL/postgresql+psycopg2:/postgresql:}"
PGURL="${PGURL/postgresql+psycopg:/postgresql:}"

CANDIDATES="
  SELECT u.id FROM users u
  WHERE u.email_verified_at IS NULL
    AND u.is_site_admin = false
    AND NOT EXISTS (SELECT 1 FROM league_memberships m WHERE m.user_id = u.id OR m.invited_by_user_id = u.id)
    AND NOT EXISTS (SELECT 1 FROM leagues l WHERE l.created_by_user_id = u.id)
    AND NOT EXISTS (SELECT 1 FROM ledger_events e WHERE e.created_by_user_id = u.id OR e.voided_by_user_id = u.id)
    AND NOT EXISTS (SELECT 1 FROM players p WHERE p.linked_user_id = u.id)
"

echo "== Account totals =="
psql "$PGURL" -X -v ON_ERROR_STOP=1 -c "
  SELECT count(*) AS total_users,
         count(*) FILTER (WHERE email_verified_at IS NULL) AS unverified,
         (SELECT count(*) FROM ($CANDIDATES) c) AS purge_candidates
  FROM users;"

echo "== Purge candidates by signup day =="
psql "$PGURL" -X -v ON_ERROR_STOP=1 -c "
  SELECT date_trunc('day', created_at)::date AS day, count(*)
  FROM users WHERE id IN ($CANDIDATES) GROUP BY 1 ORDER BY 1 DESC LIMIT 30;"

echo "== Sample of purge candidates (newest 40) =="
psql "$PGURL" -X -v ON_ERROR_STOP=1 -c "
  SELECT email, created_at, last_login_at FROM users
  WHERE id IN ($CANDIDATES) ORDER BY created_at DESC LIMIT 40;"

echo "== Unverified accounts that will be KEPT because they have data (review manually) =="
psql "$PGURL" -X -v ON_ERROR_STOP=1 -c "
  SELECT email, created_at FROM users
  WHERE email_verified_at IS NULL AND id NOT IN ($CANDIDATES) ORDER BY created_at DESC LIMIT 40;"

if [[ "${1:-}" != "--delete" ]]; then
  echo
  echo "Preview only. Re-run with --delete to back up and purge."
  exit 0
fi

BACKUP="boker-backup-$(date +%Y%m%d-%H%M%S).dump"
echo "== Backing up to $BACKUP =="
pg_dump "$PGURL" -Fc -f "$BACKUP"
ls -lh "$BACKUP"

echo "== Deleting =="
psql "$PGURL" -X -v ON_ERROR_STOP=1 <<SQL
BEGIN;
CREATE TEMP TABLE purge_ids ON COMMIT DROP AS $CANDIDATES;
SELECT count(*) AS deleting FROM purge_ids;
DELETE FROM users WHERE id IN (SELECT id FROM purge_ids);
COMMIT;
SQL

psql "$PGURL" -X -c "SELECT count(*) AS remaining_users, count(*) FILTER (WHERE email_verified_at IS NULL) AS remaining_unverified FROM users;"
echo "Done. Backup: $BACKUP (restore with: pg_restore --clean -d <plain postgresql:// URL> $BACKUP)"
