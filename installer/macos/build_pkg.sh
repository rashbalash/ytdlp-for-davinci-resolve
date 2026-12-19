#!/usr/bin/env bash
# Build dist/<AppId>-<version>.pkg (per-user install, no admin). Run from anywhere on a Mac.
#
# Unsigned by default. To sign and notarise set:
#   MACOS_INSTALLER_IDENTITY   "Developer ID Installer: Name (TEAMID)"
#   APPLE_API_KEY_PATH         App Store Connect API key (.p8) file
#   APPLE_API_KEY_ID, APPLE_API_ISSUER_ID
# Optional: MACOS_KEYCHAIN_PATH (keychain holding the identity).
# Names, identifiers, locations and the version come from scripts/mac_pkg_info.py.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
py="${PYTHON:-python3}"
info() { "$py" "$root/scripts/mac_pkg_info.py" --field "$1"; }

pkg_name="$(info pkg_name)"
entry_name="$(info entry_dest_name)"
script_id="$(info script_identifier)"
app_id="$(info app_identifier)"
script_loc="$(info script_location)"
app_loc="$(info app_location)"
version="$(info version)"
script_pkg_file="$(info script_pkg_file)"
app_pkg_file="$(info app_pkg_file)"

work="$(mktemp -d "${TMPDIR:-/tmp}/rf-pkg.XXXXXX")"
trap 'rm -rf "$work"' EXIT

mkdir -p "$work/root-script" "$work/root-app" "$work/components" "$root/dist"

# Stage: entry script (renamed to the product name) and the rf package plus licence files.
cp "$root/src/Resolve Fetch.py" "$work/root-script/$entry_name"
cp -R "$root/src/rf/." "$work/root-app/"
find "$work/root-app" -name __pycache__ -type d -prune -exec rm -rf {} +
find "$work/root-app" -name '*.pyc' -delete
for f in LICENSE NOTICE THIRD_PARTY_NOTICES.md; do
    [ -f "$root/$f" ] && cp "$root/$f" "$work/root-app/$f"
done

pkgbuild --root "$work/root-script" --identifier "$script_id" --version "$version" \
    --install-location "$script_loc" "$work/components/$script_pkg_file"
pkgbuild --root "$work/root-app" --identifier "$app_id" --version "$version" \
    --install-location "$app_loc" "$work/components/$app_pkg_file"

"$py" "$root/scripts/mac_pkg_info.py" --distribution "$work/distribution.xml"

unsigned="$work/unsigned.pkg"
final="$root/dist/$pkg_name"
productbuild --distribution "$work/distribution.xml" \
    --package-path "$work/components" "$unsigned"

if [ -z "${MACOS_INSTALLER_IDENTITY:-}" ]; then
    cp "$unsigned" "$final"
    echo "Built UNSIGNED $final (set MACOS_INSTALLER_IDENTITY to sign)."
    exit 0
fi

sign_args=(--sign "$MACOS_INSTALLER_IDENTITY")
[ -n "${MACOS_KEYCHAIN_PATH:-}" ] && sign_args+=(--keychain "$MACOS_KEYCHAIN_PATH")
productsign "${sign_args[@]}" "$unsigned" "$final"

if [ -z "${APPLE_API_KEY_PATH:-}" ] || [ -z "${APPLE_API_KEY_ID:-}" ] \
    || [ -z "${APPLE_API_ISSUER_ID:-}" ]; then
    echo "Built signed but NOT notarised $final (APPLE_API_* not all set)."
    exit 0
fi

xcrun notarytool submit "$final" --wait \
    --key "$APPLE_API_KEY_PATH" --key-id "$APPLE_API_KEY_ID" --issuer "$APPLE_API_ISSUER_ID"
xcrun stapler staple "$final"
echo "Built signed, notarised and stapled $final"
