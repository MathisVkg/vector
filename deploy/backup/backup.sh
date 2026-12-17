#!/bin/sh
# vector database backups (TASK-020). Runs in the `backup` service of docker-compose.yml
# (image postgres:16, the same pg_dump as the database).
#
#   backup.sh loop          every day at BACKUP_TIME (TZ), keep 7 daily + 4 weekly copies
#   backup.sh run [label]   one backup now (label "manual": kept apart, the last 5)
#   backup.sh prune         apply the retention only
#
# Files: $BACKUP_DIR/{daily,weekly,manual}/vector-<YYYY-MM-DD_HHMMSS>.dump (pg_dump custom
# format, restore with pg_restore) and $BACKUP_DIR/status.json, which the backend shows on the
# System page. Dumps are readable by root only; status.json by everyone.
set -u

BACKUP_DIR=${BACKUP_DIR:-/backups}
BACKUP_TIME=${BACKUP_TIME:-03:30}
KEEP_DAILY=${BACKUP_KEEP_DAILY:-7}
KEEP_WEEKLY=${BACKUP_KEEP_WEEKLY:-4}
KEEP_MANUAL=${BACKUP_KEEP_MANUAL:-5}
PG_HOST=${PGHOST:-db}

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
		rm -f "$dir/$name" && log "removed old backup $(basename "$dir")/$name"
	done
}

prune() {
	prune_dir "$BACKUP_DIR/daily" "$KEEP_DAILY"
	prune_dir "$BACKUP_DIR/weekly" "$KEEP_WEEKLY"
	prune_dir "$BACKUP_DIR/manual" "$KEEP_MANUAL"
	rm -f "$BACKUP_DIR"/*/*.partial 2>/dev/null || true
}

json_escape() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g' | tr -d '\n\r'; }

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
	case $label in daily | manual) ;; *) label=daily ;; esac
	mkdir -p "$BACKUP_DIR/daily" "$BACKUP_DIR/weekly" "$BACKUP_DIR/manual"
	name="vector-$(date +%Y-%m-%d_%H%M%S).dump"
	target="$BACKUP_DIR/$label/$name"
	log "starting $label backup → $label/$name"
	umask 077
	if err=$(pg_dump --format=custom --no-owner --host="$PG_HOST" --username="$POSTGRES_USER" \
		--dbname="$POSTGRES_DB" --file="$target.partial" 2>&1) && [ -s "$target.partial" ]; then
		mv -f "$target.partial" "$target"
		size=$(wc -c <"$target" | tr -d ' ')
		# the first scheduled backup of each 7 days is also kept as a weekly copy
		if [ "$label" = daily ] && [ -z "$(find "$BACKUP_DIR/weekly" -name '*.dump' -mtime -6 2>/dev/null)" ]; then
			cp -p "$target" "$BACKUP_DIR/weekly/$name" && log "kept as weekly copy"
		fi
		umask 022
		write_status ok "$label/$name" "$size" ""
		log "done: $label/$name, $size bytes"
		prune
		return 0
	fi
	rm -f "$target.partial"
	umask 022
	write_status error "$label/$name" 0 "pg_dump failed: $(printf '%s' "$err" | tail -n 1)"
	log "FAILED: $err"
	return 1
}

loop() {
	log "scheduled every day at $BACKUP_TIME (${TZ:-UTC}); keeping $KEEP_DAILY daily, $KEEP_WEEKLY weekly"
	while :; do
		if [ "$(date +%H:%M)" = "$BACKUP_TIME" ]; then
			run daily || true
			sleep 61 # past this minute
		fi
		sleep 20
	done
}

case ${1:-loop} in
loop) loop ;;
run) run "${2:-manual}" ;;
prune) prune ;;
*)
	echo "usage: backup.sh [loop|run [daily|manual]|prune]" >&2
	exit 2
	;;
esac
