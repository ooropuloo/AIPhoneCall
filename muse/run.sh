#!/bin/sh
# Wrapper for Muse drop-in commands phone.call / phone.call_list / phone.result.
# musegadget runs drop-ins as the --run-as user with a scrubbed env (HOME, USER, LOGNAME, PATH, LANG only)
# and no shell, so PulseAudio / user D-Bus variables are added here.
# Usage: run.sh muse-call|muse-call-list|muse-result   (JSON on stdin, JSON on stdout)
set -eu
case "${1:-}" in
    muse-call|muse-result|muse-call-list) ;;
    *) echo "run.sh: unsupported subcommand: ${1:-<none>}" >&2; exit 2 ;;
esac
uid="$(id -u)"
XDG_RUNTIME_DIR="/run/user/$uid"
DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
PYTHONIOENCODING=utf-8
export XDG_RUNTIME_DIR DBUS_SESSION_BUS_ADDRESS PYTHONIOENCODING
if [ ! -d "$XDG_RUNTIME_DIR" ]; then
    echo "run.sh: $XDG_RUNTIME_DIR missing (user session not running; enable linger for $(id -un))" >&2
    exit 3
fi
cd @HOME@/phonebridge
exec /usr/bin/python3 @HOME@/phonebridge/phonecall.py "$1"
