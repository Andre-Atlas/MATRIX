#!/bin/sh
# Builds MATRIX.app from this folder and, with `install`, copies it to Applications. Needs only the Apple command line
# tools (swiftc). The app is signed ad hoc: it was built on this Mac, so it opens without an Apple developer account.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
repository=$(cd "$here/../.." && pwd)
app="$here/build/MATRIX.app"

[ "$(uname -s)" = Darwin ] || { echo "mac-app: o app so e montado no macOS." >&2; exit 1; }
command -v swiftc >/dev/null 2>&1 || {
	echo "mac-app: faltam as ferramentas de linha de comando da Apple. Rode: xcode-select --install" >&2; exit 1; }

rm -rf "$here/build"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
swiftc -O -module-name MATRIX -target "$(uname -m)-apple-macos13.0" -o "$app/Contents/MacOS/MATRIX" "$here"/Sources/*.swift
cp "$here/Resources/MATRIX.icns" "$here/Resources/icon.png" "$here/Resources/splash.html" "$app/Contents/Resources/"
cp "$here/Info.plist" "$app/Contents/Info.plist"
plutil -replace MatrixRepository -string "$repository" "$app/Contents/Info.plist"
codesign --force --sign - "$app" 2>/dev/null
echo "mac-app: montado em $app ($(du -sh "$app" | cut -f1 | tr -d ' '))"

[ "${1:-}" = install ] || exit 0

folder=/Applications
[ -w "$folder" ] || { folder="$HOME/Applications"; mkdir -p "$folder"; }
target="$folder/MATRIX.app"
if [ -e "$target" ]; then
	owner=$(plutil -extract CFBundleIdentifier raw "$target/Contents/Info.plist" 2>/dev/null || true)
	[ "$owner" = local.matrix.app ] || { echo "mac-app: ja existe outro app em $target; nao mexi nele." >&2; exit 1; }
	if pgrep -f "^$target/Contents/MacOS/MATRIX" >/dev/null; then
		echo "mac-app: o MATRIX esta aberto. Feche o app e rode de novo." >&2; exit 1
	fi
	rm -rf "$target"
fi
ditto "$app" "$target"
# Without this, Spotlight and `open -a MATRIX` may take a while to know the app.
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$target" || true
echo "mac-app: instalado em $target. Abra pelo Launchpad, pelo Spotlight ou pela pasta Aplicativos."
