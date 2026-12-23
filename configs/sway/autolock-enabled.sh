#!/bin/sh
# Exit 0 if automatic screen lock is enabled in dmon config (default: enabled).
[ "$("$(dirname "$0")/dmon-run.sh" config lock.autolock true 2>/dev/null)" != false ]
