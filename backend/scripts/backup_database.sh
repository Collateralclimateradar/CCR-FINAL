#!/usr/bin/env bash
# Make an encrypted backup, restore it into an empty database and try the
# pending migrations there. The source database is only read.
#
# DATABASE_URL       the database to back up
# RESTORE_URL        an empty, temporary database for the trial
# BACKUP_PASSPHRASE  at least 20 characters. Without it, the backup is lost.
# BACKUP_FILE        the encrypted file to write
#
# The workflow logs are public, so errors never print connection details.
set -euo pipefail
cd "$(dirname "$0")/.."

fail() { echo "Backup failed: $1" >&2; exit 1; }

[ "${#BACKUP_PASSPHRASE}" -ge 20 ] || fail "the passphrase needs at least 20 characters."

# Accept the address formats that the application accepts.
plain_url() { sed -E 's#^postgres(ql)?(\+[a-z0-9]+)?://#postgresql://#' <<<"$1"; }
source_url="$(plain_url "$DATABASE_URL")"
restore_url="$(plain_url "$RESTORE_URL")"
[ "$source_url" != "$restore_url" ] || fail "the trial database is the source database."

ask() { psql "$1" --no-psqlrc -XAtq -c "$2" 2>/dev/null; }
tables="SELECT string_agg(tablename, ',' ORDER BY tablename) FROM pg_tables WHERE schemaname = 'public'"
[ -z "$(ask "$restore_url" "$tables")" ] || fail "the trial database is not empty."

encrypt() {
  gpg --batch --yes --quiet --pinentry-mode loopback --passphrase-fd 3 \
    --symmetric --cipher-algo AES256 --s2k-digest-algo SHA512 --s2k-count 65011712 \
    --output "$BACKUP_FILE" 3<<<"$BACKUP_PASSPHRASE"
}
decrypt() {
  gpg --batch --quiet --pinentry-mode loopback --passphrase-fd 3 \
    --decrypt "$BACKUP_FILE" 3<<<"$BACKUP_PASSPHRASE" 2>/dev/null
}

# The unencrypted data goes through a pipe and is never written to disk.
pg_dump "$source_url" --format=custom --schema=public --no-owner --no-acl 2>/dev/null \
  | encrypt || fail "the database could not be read."
echo "Encrypted backup written."

decrypt | pg_restore --dbname="$restore_url" --clean --if-exists --no-owner --no-acl \
  --exit-on-error >/dev/null 2>&1 || fail "the backup could not be restored."
version="SELECT version_num FROM alembic_version"
[ "$(ask "$source_url" "$tables")" = "$(ask "$restore_url" "$tables")" ] || fail "tables are missing."
[ "$(ask "$source_url" "$version")" = "$(ask "$restore_url" "$version")" ] || fail "the versions differ."
echo "The backup was restored into a temporary database. Version: $(ask "$restore_url" "$version")"

DATABASE_URL="$restore_url" alembic upgrade head >/dev/null 2>&1 \
  || fail "the backup is good, but the migrations do not apply to this data. Do not migrate."
echo "The pending migrations work on this data. Version: $(ask "$restore_url" "$version")"
