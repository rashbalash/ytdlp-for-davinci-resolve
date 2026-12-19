#!/bin/sh
# Template: scripts/mac_pkg_info.py (preinstall option) fills the placeholder between at-signs.
# preinstall of the app component: remove the previous version's code folder so files that a
# newer version no longer ships cannot linger. Tools, settings and logs next to it are kept.
# The package installs in the current user's home domain, so the folder is under $HOME.
# Never fails the install: anything unexpected means "do nothing".

if [ -z "${HOME:-}" ] || [ "$HOME" = "/" ]; then
    exit 0
fi
app_dir="$HOME/@APP_DIR@"
if [ -d "$app_dir" ] && [ ! -L "$app_dir" ]; then
    rm -rf "$app_dir" || true
fi
exit 0
