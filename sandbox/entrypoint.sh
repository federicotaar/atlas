#!/bin/sh
# Schermo virtuale + desktop leggero. Nessun viewer acceso di default.
rm -f /tmp/.X99-lock
Xvfb :99 -screen 0 1280x800x24 -nolisten tcp &
sleep 1
fluxbox >/dev/null 2>&1 &
exec sleep infinity
