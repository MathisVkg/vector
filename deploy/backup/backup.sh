#!/bin/sh
# vector database backups (TASK-020). Runs in the `backup` service of docker-compose.yml
# (image postgres:16, the same pg_dump as the database).
#
#   backup.sh loop            every day at BACKUP_TIME (TZ), keep 7 daily + 4 weekly copies; the
#                             app's requests (every 15 s); on Sunday the restore check (TASK-027)
#   backup.sh run [label] [note]  one backup now (label "manual": kept apart, the last 5)
#   backup.sh check           the restore check now: the newest backup into a temporary database
#   backup.sh requests        handle the waiting requests once
#   backup.sh prune           apply the retention only
#
# Files: $BACKUP_DIR/{daily,weekly,manual}/vector-<YYYY-MM-DD_HHMMSS>.dump (pg_dump custom
# format, restore with pg_restore) and $BACKUP_DIR/status.json, which the backend shows on the
# System page. Next to each dump: <name>.json (kind, note, size, sha256, duration, result).
# service.json: this service takes requests; running.json: what runs now; last_request.json: the
# result of the app's last request; restore_check.json: the last restore check.
#
# Dumps are readable by root and by the backend's group (BACKUP_READ_GID, for the download on
# the System page); the *.json files by everyone. The backend mounts this folder read only: it
# asks for work with a small file in REQUEST_DIR (its own volume), which is checked here: only
# the actions backup, delete (a manual backup) and restore_check exist.
set -u

BACKUP_DIR=${BACKUP_DIR:-/backups}
BACKUP_TIME=${BACKUP_TIME:-03:30}
KEEP_DAILY=${BACKUP_KEEP_DAILY:-7}
KEEP_WEEKLY=${BACKUP_KEEP_WEEKLY:-4}
KEEP_MANUAL=${BACKUP_KEEP_MANUAL:-5}
PG_HOST=${PGHOST:-db}
REQUEST_DIR=${REQUEST_DIR:-/backup-requests}
READ_GID=${BACKUP_READ_GID:-1000}                  # the `vector` user of the backend image
POLL_S=${BACKUP_POLL_S:-15}
CHECK_DB=${RESTORE_CHECK_DB:-vector_restore_check} # must end with _restore_check
CHECK_DAY=${RESTORE_CHECK_DAY:-7}                  # 1 = Monday … 7 = Sunday
KEEP_FAILED=5                                      # notes of failed backups kept per folder
LOCK="$BACKUP_DIR/.lock"
NAME_RE='vector-[0-9]\{4\}-[0-9][0-9]-[0-9][0-9]_[0-9]\{6\}'

log() { echo "$(date '+%Y-%m-%d %H:%M:%S %Z') backup: $*"; }

# Keep the newest $2 *.dump files in folder $1 (names sort by time), delete the rest.
prune_dir() {
	dir=$1
	keep=$2
	[ -d "$dir" ] || return 0
	count=$(ls -1 "$dir" 2>/dev/null | grep -c '\.dump$')
	excess=$((count - keep))
	[ "$excess" -gt 0 ] || return 0
	ls -1 "$dir" | grep '\.dump$' | sort | head -n "$excess" | while read -r name; do
		rm -f "${dir:?}/${name:?}" "${dir:?}/${name%.dump}.json" &&
			log "removed old backup $(basename "$dir")/$name"
	done
}

# Notes without a dump are failed backups: keep the newest few.
prune_failed() {
	dir=$1
	[ -d "$dir" ] || return 0
	ls -1r "$dir" | grep '\.json$' | while read -r name; do
		[ -f "$dir/${name%.json}.dump" ] || echo "$name"
	done | tail -n +$((KEEP_FAILED + 1)) | while read -r name; do
		rm -f "${dir:?}/${name:?}"
	done
}

prune() {
	prune_dir "$BACKUP_DIR/daily" "$KEEP_DAILY"
	prune_dir "$BACKUP_DIR/weekly" "$KEEP_WEEKLY"
	prune_dir "$BACKUP_DIR/manual" "$KEEP_MANUAL"
	rm -f "${BACKUP_DIR:?}"/*/*.partial 2>/dev/null || true
	for folder in daily weekly manual; do prune_failed "$BACKUP_DIR/$folder"; done
}

json_escape() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g' | tr -d '\000-\037'; }

# Write stdin to $1 in one step, readable by everyone.
put() {
	cat >"$1.tmp" && chmod 644 "$1.tmp" && mv -f "$1.tmp" "$1"
}

# An error text for a status file: its last line, never the database password.
clean() {
	printf '%s\n' "$1" | tail -n 1 | cut -c1-300 | awk '
		BEGIN { p = ENVIRON["PGPASSWORD"] }
		{
			out = ""
			while (p != "" && (i = index($0, p))) {
				out = out substr($0, 1, i - 1) "***"
				$0 = substr($0, i + length(p))
			}
			print out $0
		}'
}

# The note file of a backup: $1 file, $2 kind, $3 note (already escaped for JSON), $4 size,
# $5 sha256, $6 time, $7 seconds, $8 true/false, $9 error
entry() {
	printf '{"file": "%s", "kind": "%s", "note": "%s", "size": %s, "sha256": "%s", "created_at": "%s", "duration_s": %s, "ok": %s, "error": "%s"}\n' \
		"$1" "$2" "$3" "$4" "$5" "$6" "$7" "$8" "$(json_escape "$9")" | put "$BACKUP_DIR/${1%.dump}.json"
}

# One job at a time, also with a `docker exec … backup.sh run manual` next to the loop.
lock() { # $1 action, $2 request id
	mkdir -p "$BACKUP_DIR"
	if ! mkdir "$LOCK" 2>/dev/null; then
		[ -f "$LOCK/pid" ] || sleep 1 # just being made
		owner=$(cat "$LOCK/pid" 2>/dev/null)
		if [ -n "$owner" ] && [ "$owner" != $$ ] && kill -0 "$owner" 2>/dev/null; then return 1; fi
		log "took over the lock of a stopped job"
	fi
	echo $$ >"$LOCK/pid"
	printf '{"action": "%s", "id": "%s", "started_at": "%s"}\n' "$1" "$2" "$(date -Iseconds)" |
		put "$BACKUP_DIR/running.json"
}

unlock() {
	rm -f "${BACKUP_DIR:?}/running.json" "${LOCK:?}/pid"
	[ ! -d "$LOCK" ] || rmdir "$LOCK"
}

wait_lock() { # the nightly backup waits for a running job (at most an hour)
	tries=0
	until lock "$1" "$2"; do
		tries=$((tries + 1))
		[ "$tries" -le 360 ] || return 1
		sleep 10
	done
}

# status.json: the last attempt, and the last good backup (kept when an attempt fails).
write_status() {
	state=$1
	file=$2
	size=$3
	message=$4
	now=$(date -Iseconds)
	last_ok_time=""
	last_ok_size=""
	last_manual_time=""
	last_manual_size=""
	if [ -f "$BACKUP_DIR/status.json" ]; then
		last_ok_time=$(sed -n 's/.*"last_ok_time": *"\([^"]*\)".*/\1/p' "$BACKUP_DIR/status.json")
		last_ok_size=$(sed -n 's/.*"last_ok_size": *\([0-9]*\).*/\1/p' "$BACKUP_DIR/status.json")
		last_manual_time=$(sed -n 's/.*"last_manual_time": *"\([^"]*\)".*/\1/p' "$BACKUP_DIR/status.json")
		last_manual_size=$(sed -n 's/.*"last_manual_size": *\([0-9]*\).*/\1/p' "$BACKUP_DIR/status.json")
	fi
	if [ "$state" = ok ]; then
		last_ok_time=$now
		last_ok_size=$size
		# TASK-024: the last manual backup, for the System page's Backups card
		case $file in manual/*)
			last_manual_time=$now
			last_manual_size=$size
			;;
		esac
	fi
	tmp="$BACKUP_DIR/status.json.tmp"
	{
		printf '{"status": "%s", "time": "%s", "file": "%s", "size_bytes": %s, ' \
			"$state" "$now" "$(json_escape "$file")" "${size:-0}"
		printf '"message": "%s", "last_ok_time": "%s", "last_ok_size": %s, ' \
			"$(json_escape "$message")" "$last_ok_time" "${last_ok_size:-0}"
		# TASK-024: the schedule and what is kept (the Backups card shows them)
		printf '"last_manual_time": "%s", "last_manual_size": %s, ' \
			"$last_manual_time" "${last_manual_size:-0}"
		printf '"schedule": "%s", "tz": "%s", "keep_daily": %s, "keep_weekly": %s, "keep_manual": %s}\n' \
			"$BACKUP_TIME" "${TZ:-UTC}" "$KEEP_DAILY" "$KEEP_WEEKLY" "$KEEP_MANUAL"
	} >"$tmp"
	chmod 644 "$tmp"
	mv -f "$tmp" "$BACKUP_DIR/status.json"
}

run() {
	label=${1:-daily}
	note=${2:-} # escaped for JSON
	LAST_FILE=""
	LAST_ERROR=""
	case $label in daily | manual) ;; *) label=daily ;; esac
	case $label in daily) kind=nightly ;; *) kind=$label ;; esac
	mkdir -p "$BACKUP_DIR/daily" "$BACKUP_DIR/weekly" "$BACKUP_DIR/manual"
	name="vector-$(date +%Y-%m-%d_%H%M%S).dump"
	target="$BACKUP_DIR/$label/$name"
	created=$(date -Iseconds)
	begin=$(date +%s)
	log "starting $label backup → $label/$name"
	umask 077
	if err=$(pg_dump --format=custom --no-owner --host="$PG_HOST" --username="$POSTGRES_USER" \
		--dbname="$POSTGRES_DB" --file="$target.partial" 2>&1) && [ -s "$target.partial" ]; then
		# readable by the backend's group only (the download); root only when that fails
		chgrp "$READ_GID" "$target.partial" 2>/dev/null && chmod 640 "$target.partial"
		mv -f "$target.partial" "$target"
		size=$(wc -c <"$target" | tr -d ' ')
		sha=$(sha256sum <"$target" | cut -d' ' -f1)
		took=$(($(date +%s) - begin))
		weekly=""
		# the first scheduled backup of each 7 days is also kept as a weekly copy
		if [ "$label" = daily ] && [ -z "$(find "$BACKUP_DIR/weekly" -name '*.dump' -mtime -6 2>/dev/null)" ]; then
			cp -p "$target" "$BACKUP_DIR/weekly/$name" && weekly=yes && log "kept as weekly copy"
		fi
		umask 022
		entry "$label/$name" "$kind" "$note" "$size" "$sha" "$created" "$took" true ""
		if [ -n "$weekly" ]; then
			entry "weekly/$name" weekly "" "$size" "$sha" "$created" "$took" true ""
		fi
		write_status ok "$label/$name" "$size" ""
		log "done: $label/$name, $size bytes"
		LAST_FILE="$label/$name"
		prune
		return 0
	fi
	rm -f "${target:?}.partial"
	umask 022
	LAST_ERROR="pg_dump failed: $(clean "$err")"
	entry "$label/$name" "$kind" "$note" 0 "" "$created" "$(($(date +%s) - begin))" false "$LAST_ERROR"
	write_status error "$label/$name" 0 "$LAST_ERROR"
	log "FAILED: $(clean "$err")"
	prune
	return 1
}

# --- the restore check (TASK-027) ----------------------------------------------------------

# Only a throwaway database may be dropped, created or restored into: a plain name (pg_restore
# would read "dbname=…" as a connection) that ends with _restore_check and isn't the live one.
check_target() {
	t=$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')
	live=$(printf '%s' "$POSTGRES_DB" | tr '[:upper:]' '[:lower:]')
	case $t in
	"$live" | *[!a-z0-9_]*) ;;
	?*_restore_check) return 0 ;;
	esac
	log "REFUSED: the restore check must not use the database \"$1\""
	return 1
}

drop_check_db() {
	check_target "$CHECK_DB" || return 1
	dropdb --if-exists --force --host="$PG_HOST" --username="$POSTGRES_USER" "$CHECK_DB"
}

restore_check_db() { # $1 dump
	check_target "$CHECK_DB" || return 1
	createdb --host="$PG_HOST" --username="$POSTGRES_USER" --template=template0 "$CHECK_DB" &&
		pg_restore --no-owner --no-privileges --exit-on-error --host="$PG_HOST" \
			--username="$POSTGRES_USER" --dbname="$CHECK_DB" "$1"
}

count_rows() { # $1 database, $2 table; read only
	PGOPTIONS='-c default_transaction_read_only=on' psql -X -q -t -A -v ON_ERROR_STOP=1 \
		--host="$PG_HOST" --username="$POSTGRES_USER" --dbname="$1" \
		-c "select count(*) from $2" 2>/dev/null | tr -cd '0-9'
}

newest_dump() {
	for folder in daily weekly manual; do
		ls -1 "$BACKUP_DIR/$folder" 2>/dev/null | grep "^$NAME_RE\.dump$" | sed "s|\$| $folder|"
	done | sort | tail -n 1 | sed 's|\(.*\) \(.*\)|\2/\1|'
}

known_sha() { # $1 file; empty for a backup made before 1.2.0
	sed -n 's/.*"sha256": "\([0-9a-f]\{64\}\)".*/\1/p' "$BACKUP_DIR/${1%.dump}.json" 2>/dev/null
}

restore_check() {
	LAST_FILE=""
	LAST_ERROR=""
	begin=$(date +%s)
	counts=""
	dump=$(newest_dump)
	known=$(known_sha "$dump")
	log "restore check: ${dump:-no backup found} → $CHECK_DB"
	if ! check_target "$CHECK_DB"; then
		LAST_ERROR="refused: \"$CHECK_DB\" is not a throwaway database name"
	elif [ -z "$dump" ]; then
		LAST_ERROR="no backup to check"
	elif [ -n "$known" ] && [ "$known" != "$(sha256sum <"$BACKUP_DIR/$dump" | cut -d' ' -f1)" ]; then
		LAST_ERROR="the file changed since it was written (sha256)"
	elif ! err=$(drop_check_db 2>&1 && restore_check_db "$BACKUP_DIR/$dump" 2>&1); then
		LAST_ERROR="restore failed: $(clean "$err")"
	else
		for table in users plans set_logs; do
			restored=$(count_rows "$CHECK_DB" "$table")
			now_live=$(count_rows "$POSTGRES_DB" "$table")
			counts="$counts${counts:+, }\"$table\": {\"backup\": ${restored:-null}, \"live\": ${now_live:-null}}"
			problem=""
			if [ -z "$restored" ] || [ -z "$now_live" ]; then
				problem="table $table could not be read"
			elif [ "$restored" -eq 0 ] && { [ "$table" = users ] || [ "$now_live" -gt 0 ]; }; then
				problem="table $table is empty in the backup"
			elif [ "$now_live" -ge 20 ] && [ $((restored * 2)) -lt "$now_live" ]; then
				problem="table $table has less than half of the live rows"
			fi
			LAST_ERROR=${LAST_ERROR:-$problem}
		done
	fi
	# never leave the copy behind
	if check_target "$CHECK_DB" >/dev/null; then
		drop_check_db >/dev/null 2>&1 || log "could not drop $CHECK_DB"
	fi
	state=passed
	[ -z "$LAST_ERROR" ] || state=failed
	LAST_FILE=$dump
	printf '{"status": "%s", "time": "%s", "file": "%s", "duration_s": %s, "counts": {%s}, "error": "%s"}\n' \
		"$state" "$(date -Iseconds)" "$dump" "$(($(date +%s) - begin))" "$counts" \
		"$(json_escape "$LAST_ERROR")" | put "$BACKUP_DIR/restore_check.json"
	log "restore check $state${LAST_ERROR:+: $LAST_ERROR}"
	[ "$state" = passed ]
}

# --- requests from the app (TASK-027) --------------------------------------------------------

delete_manual() { # $1 "manual/<name>.dump": nothing else can be deleted
	LAST_FILE=""
	LAST_ERROR=""
	if ! printf '%s' "$1" | grep -q "^manual/$NAME_RE\.dump$"; then
		LAST_ERROR="only a manual backup can be deleted"
		return 1
	fi
	LAST_FILE=$1
	rm -f "${BACKUP_DIR:?}/${1:?}" "${BACKUP_DIR:?}/${1%.dump}.json"
	log "deleted $1"
}

field() { # $1 name, $2 pattern: one text value of the request in $body
	printf '%s\n' "$body" | sed -n "s#.*\"$1\": \"\($2\)\".*#\1#p" | head -n 1
}

handle_requests() {
	[ -d "$REQUEST_DIR" ] || return 0
	for path in "$REQUEST_DIR"/*.json; do
		[ -f "$path" ] && [ ! -L "$path" ] || continue
		body=$(head -c 4000 "$path")
		id=$(basename "$path" .json)
		action=$(field action '[a-z_]*')
		by=$(field requested_by '[0-9a-f-]*')
		file=$(field file '[A-Za-z0-9/_.-]*')
		# the note stays escaped as the app wrote it (no bare quote can be in it)
		req_note=$(field note '\([^"\\]\|\\["\\/bfnrtu]\)*')
		printf '%s' "$id" | grep -q '^[0-9a-f]\{32\}$' || id=""
		case "$id:$action" in
		?*:backup | ?*:delete | ?*:restore_check) ;;
		*)
			log "ignored an unreadable request"
			rm -f "${path:?}"
			continue
			;;
		esac
		lock "$action" "$id" || return 0 # another job runs: next round
		rm -f "${path:?}"
		if [ -e "$path" ]; then # never the same request twice
			unlock
			log "request $id can't be removed: not handled"
			return 1
		fi
		log "request $id: $action ${file:-} by $by"
		ok=true
		case $action in
		backup) run manual "$req_note" || ok=false ;;
		delete) delete_manual "$file" || ok=false ;;
		restore_check) restore_check || ok=false ;;
		esac
		printf '{"id": "%s", "action": "%s", "ok": %s, "time": "%s", "file": "%s", "error": "%s"}\n' \
			"$id" "$action" "$ok" "$(date -Iseconds)" "$LAST_FILE" "$(json_escape "$LAST_ERROR")" |
			put "$BACKUP_DIR/last_request.json"
		unlock
	done
}

nightly() {
	wait_lock nightly "" || {
		log "FAILED: another job has been running for an hour"
		return 1
	}
	if run daily && [ "$(date +%u)" = "$CHECK_DAY" ]; then restore_check || true; fi
	unlock
}

# The backend (its group) puts its requests here; a new volume belongs to root.
open_request_dir() {
	[ -d "$REQUEST_DIR" ] || return 0
	chown "$READ_GID:$READ_GID" "$REQUEST_DIR" 2>/dev/null && chmod 770 "$REQUEST_DIR"
}

start() {
	mkdir -p "$BACKUP_DIR"
	unlock # left by a stopped container
	open_request_dir || log "requests from the app are off: $REQUEST_DIR can't be prepared"
	printf '{"requests": true, "started_at": "%s"}\n' "$(date -Iseconds)" | put "$BACKUP_DIR/service.json"
	drop_check_db >/dev/null 2>&1 || true # a copy left by a stopped check
}

loop() {
	log "scheduled every day at $BACKUP_TIME (${TZ:-UTC}); keeping $KEEP_DAILY daily, $KEEP_WEEKLY weekly"
	start
	at=$(printf '%s' "$BACKUP_TIME" | tr -cd '0-9')
	at=${at:-0330}
	# started after today's time: the next one is tomorrow
	done_on=""
	[ "$(date +%H%M)" -le "$at" ] || done_on=$(date +%F)
	while :; do
		# "at or after", once a day: a check or manual backup may run over the exact minute
		if [ "$done_on" != "$(date +%F)" ] && [ "$(date +%H%M)" -ge "$at" ]; then
			done_on=$(date +%F)
			nightly || true
		fi
		handle_requests || true
		sleep "$POLL_S"
	done
}

one_job() { # a job started by hand
	lock "$1" "" || {
		echo "A backup is already running." >&2
		exit 3
	}
	shift
	"$@"
	code=$?
	unlock
	exit $code
}

case ${1:-loop} in
loop) loop ;;
run) one_job backup run "${2:-manual}" "$(json_escape "${3:-}")" ;;
check) one_job restore_check restore_check ;;
requests) handle_requests ;;
prune) prune ;;
*)
	echo "usage: backup.sh [loop|run [daily|manual] [note]|check|requests|prune]" >&2
	exit 2
	;;
esac
