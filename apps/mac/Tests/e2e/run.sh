#!/bin/bash
# Opens and closes the installed app on a Mac with nothing on it, against a fake docker and the real web in mock mode (CI only: it writes
# /usr/local/bin/docker, /Applications/Docker.app and deploy/.env). The app says what it did in ~/Library/Logs/MATRIX/app.log.
set -euo pipefail
[ "${CI:-}" = true ] || { echo "run.sh: only in CI" >&2; exit 1; }
here=$(cd "$(dirname "$0")" && pwd)
S=/tmp/matrix-app-e2e
log="$HOME/Library/Logs/MATRIX/app.log"
shots=${SHOTS:-$S/shots}
mkdir -p "$S" "$shots"
cp "$here/other.py" "$S/"
ln -sf "$(command -v node)" "$S/node"   # the app does not get the PATH of the workflow
rm -rf "$S/web"
cp -R apps/web/.next/standalone "$S/web"   # built by the workflow
cp -R apps/web/.next/static "$S/web/.next/static"
sudo install -m 755 "$here/docker" /usr/local/bin/docker
sed 's/change-me/ci-value/' deploy/.env.example | sed 's|^MATRIX_WEB_ORIGIN=.*|MATRIX_WEB_ORIGIN=http://localhost:3000|' > deploy/.env

# A Docker.app that takes a few seconds to answer.
fake=/Applications/Docker.app
mkdir -p "$fake/Contents/MacOS"
printf '#!/bin/sh\nsleep 3\ntouch %s/docker-up\n' "$S" > "$fake/Contents/MacOS/Docker"
chmod +x "$fake/Contents/MacOS/Docker"
cat > "$fake/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict><key>CFBundleIdentifier</key><string>com.docker.docker</string>
<key>CFBundleExecutable</key><string>Docker</string><key>CFBundleName</key><string>Docker</string>
<key>CFBundlePackageType</key><string>APPL</string></dict></plist>
PLIST
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$fake"

step() { echo "== $1"; : > "$log"; }
saw() { grep -q "$1" "$log"; }
wait_for() {  # text seconds
	for _ in $(seq 1 $(($2 * 4))); do if saw "$1"; then return 0; fi; sleep 0.25; done
	echo "never saw: $1"; cat "$log" "$HOME"/Library/Logs/MATRIX/*.log "$S/calls"; screencapture -x "$shots/erro.png" || true; exit 1
}
running() { pgrep -f '^/Applications/MATRIX.app/Contents/MacOS/MATRIX' >/dev/null; }
wait_gone() { for _ in $(seq 1 80); do if ! running; then return 0; fi; sleep 0.25; done; echo "still open"; cat "$log"; exit 1; }
shot() { screencapture -x "$shots/$1.png" || true; }
quit() { osascript -e 'quit app "MATRIX"' || true; }
answers() { curl -fsS -o /dev/null --max-time 2 http://127.0.0.1:3000/ 2>/dev/null; }
mkdir -p "$(dirname "$log")"

step "Docker closed: the app opens it, turns MATRIX on and shows it"
rm -f "$S/docker-up"
echo 4 > "$S/slow"
open /Applications/MATRIX.app
sleep 7; shot 1-ligando
wait_for "ready seconds=" 60
wait_for "page /login Sign in · MATRIX true true" 20   # title, secure context, clipboard
wait_for "models ok=false" 40
sleep 1; shot 2-no-ar
answers
rm "$S/slow"

step "Closing turns MATRIX off"
quit
wait_for "stopped ok=true" 20
wait_gone
! answers
grep -q -- "--profile \* stop" "$S/calls"

step "Opening again, with Docker on"
open /Applications/MATRIX.app
wait_for "ready seconds=" 30

step "A running job: the app asks before turning off"
echo 2 > "$S/jobs"
quit
wait_for "closing with running jobs=2" 10
sleep 2; shot 3-trabalho
answers
running
pkill -f '^/Applications/MATRIX.app/Contents/MacOS/MATRIX'; wait_gone
rm "$S/jobs"

step "Signing in, and set to stay on: closing leaves MATRIX running, and the session is there when it opens again"
defaults write local.matrix.app keepRunningWhenClosed -bool true
open /Applications/MATRIX.app
wait_for "page /login" 30
sleep 1
osascript -e 'tell application "System Events"
keystroke "demo@example.com"
keystroke tab
keystroke "demo-password-123"
keystroke return
end tell'
wait_for "page /projects MATRIX" 20
sleep 2; shot 7-dentro
quit
wait_gone
saw "closed, left on"
answers
: > "$log"
open /Applications/MATRIX.app
wait_for "page /projects MATRIX" 30
defaults delete local.matrix.app keepRunningWhenClosed
quit
wait_for "stopped ok=true" 20
wait_gone

step "Touch ID, with a key in software: turned on in Settings, asked for at the next opening, and the password still there"
MATRIX_APP_FAKE_TOUCH_ID=1 make mac-app-install
defaults write local.matrix.app keepRunningWhenClosed -bool true
defaults write local.matrix.app e2eScript -string "$(cat "$here/touch.js")"
open /Applications/MATRIX.app
wait_for "touch create ok" 60
wait_for "touch on" 20
sleep 2; shot 8-ligado
quit; wait_gone
defaults delete local.matrix.app e2eScript
test "$(stat -f %Lp "$HOME/Library/Application Support/MATRIX/touch-id.json")" = 600
: > "$log"
open /Applications/MATRIX.app
wait_for "page /login" 30          # the session of before is gone
wait_for "touch sign ok" 20
wait_for "page /projects MATRIX" 20
quit; wait_gone
defaults write local.matrix.app fakeTouchCancel -bool true
: > "$log"
open /Applications/MATRIX.app
wait_for "touch sign cancelled" 30
sleep 1; shot 9-digital-cancelada
! saw "page /projects"
osascript -e 'tell application "System Events"
keystroke "demo@example.com"
keystroke tab
keystroke "demo-password-123"
keystroke return
end tell'
wait_for "page /projects MATRIX" 20
quit; wait_gone
: > "$log"
open /Applications/MATRIX.app
wait_for "touch sign cancelled" 30 # not signed in by the password of before
! saw "page /projects"
quit; wait_gone
defaults delete local.matrix.app fakeTouchCancel
defaults delete local.matrix.app keepRunningWhenClosed
rm "$HOME/Library/Application Support/MATRIX/touch-id.json"
make mac-app-install
/Applications/MATRIX.app/Contents/MacOS/MATRIX --check-touch-id || [ $? = 2 ]

step "MATRIX goes away while the app is open"
open /Applications/MATRIX.app
wait_for "ready seconds=" 30
wait_for "page /login" 20
kill "$(cat "$S/web.pid")"; rm "$S/web.pid"
osascript -e 'tell application "System Events" to keystroke "r" using command down'
wait_for "failed O MATRIX parou de responder" 20
sleep 1; shot 6-parou
quit; wait_gone

step "Closing in the middle of turning on stops the command too"
echo 60 > "$S/slow"
open /Applications/MATRIX.app
wait_for "starting folder=" 20
sleep 4
pgrep -f "docker compose .* up -d" >/dev/null
quit
wait_gone
! pgrep -f "docker compose .* up -d" >/dev/null
rm "$S/slow"

step "Port taken"
printf 'Error response from daemon: ports are not available: exposing port TCP 127.0.0.1:3000 -> 127.0.0.1:0: listen tcp 127.0.0.1:3000: bind: address already in use\n' > "$S/fail"
python3 -m http.server 3000 --bind 127.0.0.1 >/dev/null 2>&1 & other=$!
sleep 1
open /Applications/MATRIX.app
wait_for "failed A porta 3000" 20
sleep 1; shot 4-porta-ocupada
quit; wait_gone
kill "$other"; rm "$S/fail"

step "Another program answers instead of MATRIX"
echo "Outro app" > "$S/title"
open /Applications/MATRIX.app
wait_for "failed Outro programa" 20
quit; wait_gone
rm "$S/title"

step "No Docker on the Mac"
sudo mv /usr/local/bin/docker "$S/docker-away"
open /Applications/MATRIX.app
wait_for "failed O Docker n" 20
sleep 1; shot 5-sem-docker
quit; wait_gone
sudo mv "$S/docker-away" /usr/local/bin/docker

step "The folder moved"
defaults write local.matrix.app repositoryFolder /nao/existe
open /Applications/MATRIX.app
wait_for "failed Não achei a pasta" 20
quit; wait_gone
defaults delete local.matrix.app repositoryFolder
echo "e2e ok"
