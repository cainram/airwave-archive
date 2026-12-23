#!/usr/bin/env bash
# Install (or update) Airwave Archive on an Ubuntu server, in one go:
#
#   curl -fsSL https://raw.githubusercontent.com/cainram/airwave-archive/main/install.sh | bash
#
# It does what docs/INSTALL.md does by hand: makes the app's folders in
# /srv/airwave, installs Docker (from Docker's own source) if it isn't
# there, downloads the app into ~/airwave-archive, and starts it.
# Running it again on a machine that has the app updates it; it never
# touches your recordings, audiobooks or the app's database. It asks which
# port the app's address uses (80 for a new install, so the address needs
# no port), so running it again
# is also how to change the port. The answer is kept in
# ~/airwave-archive/.env.
#
# Run it as your everyday user (not root): it asks for your password
# (sudo) for the steps that need it.

set -euo pipefail

FOLDERS=/srv/airwave
APP="$HOME/airwave-archive"
REPO=https://github.com/cainram/airwave-archive.git
PORT=80            # changed by choose_port, from the last answer or a new one
OLD_PORT=""

say()  { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
fail() { printf '\n\033[1;31mStopped: %s\033[0m\n' "$*" >&2; exit 1; }

check_machine() {
    [ "$(id -u)" -ne 0 ] || fail "run this as your everyday user, not root (leave out \"sudo\")."
    [ -r /etc/os-release ] || fail "this script is for Ubuntu; see docs/INSTALL.md for other machines."
    # shellcheck disable=SC1091
    . /etc/os-release
    [ "${ID:-}" = ubuntu ] || fail "this script is for Ubuntu (this is ${PRETTY_NAME:-unknown}); see docs/INSTALL.md."
    command -v sudo >/dev/null || fail "sudo isn't installed."
    say "Installing Airwave Archive on ${PRETTY_NAME}. You may be asked for your password."
    # When piped from curl, sudo still asks at the keyboard (/dev/tty).
    sudo true || fail "this needs your password (an administrator account)."
}

make_folders() {
    say "Making the app's folders in $FOLDERS"
    sudo mkdir -p "$FOLDERS"/library "$FOLDERS"/audiobooks "$FOLDERS"/podcasts "$FOLDERS"/inbox "$FOLDERS"/data
    # The app runs as user number 1000. Only the folders themselves change
    # owner here, so a second run is quick and leaves your files alone.
    sudo chown 1000:1000 "$FOLDERS" "$FOLDERS"/library "$FOLDERS"/audiobooks "$FOLDERS"/podcasts "$FOLDERS"/inbox "$FOLDERS"/data
}

install_docker() {
    if command -v docker >/dev/null && sudo docker compose version >/dev/null 2>&1; then
        say "Docker is already installed"
    else
        say "Installing Docker (from Docker's own source)"
        sudo apt-get update -qq
        sudo apt-get install -y -qq ca-certificates curl git >/dev/null
        sudo install -m 0755 -d /etc/apt/keyrings
        sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
        sudo chmod a+r /etc/apt/keyrings/docker.asc
        printf 'Types: deb\nURIs: https://download.docker.com/linux/ubuntu\nSuites: %s\nComponents: stable\nSigned-By: /etc/apt/keyrings/docker.asc\n' \
            "${UBUNTU_CODENAME:-$VERSION_CODENAME}" | sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null
        sudo apt-get update -qq
        sudo apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin >/dev/null
    fi
    command -v git >/dev/null || sudo apt-get install -y -qq git >/dev/null
    sudo docker info >/dev/null 2>&1 || sudo systemctl enable --now docker
    # Let you run Docker without sudo from your next login on.
    if ! grep -qw docker <<< "$(id -nG "$USER")"; then
        sudo usermod -aG docker "$USER"
    fi
}

get_app() {
    if [ -d "$APP/.git" ]; then
        say "Updating the app in $APP"
        git -C "$APP" pull --ff-only -q || fail "couldn't update $APP (were files in it changed by hand?)."
    elif [ -e "$APP" ]; then
        fail "$APP already exists but isn't a copy of the app. Move it aside and run this again."
    else
        say "Downloading the app into $APP"
        git clone -q "$REPO" "$APP"
    fi
}

# The port the app had: the last answer kept in .env, or else the one the
# running app uses (an install from before this question was asked).
port_before() {
    local kept=""
    [ ! -f "$APP/.env" ] || kept=$(sed -n 's/^AIRWAVE_PORT=//p' "$APP/.env" | tail -n 1)
    [ -n "$kept" ] || kept=$(sudo docker port airwave-archive 8000/tcp 2>/dev/null | sed -n '1s/.*://p' || true)
    printf '%s' "$kept"
}

# Whether some other program already answers on this port (the app itself
# doesn't count: it's about to be restarted on the new one).
port_taken() {
    (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null || return 1
    ! sudo docker port airwave-archive 8000/tcp 2>/dev/null | grep -q ":$1\$"
}

choose_port() {
    OLD_PORT=$(port_before)
    # A new install suggests 80: browsers use it when an address names no
    # port, so the server's address alone is enough. If something else has
    # 80, then 8000, or the next free one after it. An install that has a
    # port keeps it unless a new one is typed.
    local suggested="${OLD_PORT:-80}" answer keyboard=yes
    if [ -z "$OLD_PORT" ] && port_taken 80; then suggested=8000; fi
    while port_taken "$suggested"; do suggested=$((suggested + 1)); done
    say "Choosing the port"
    echo "A port is like an apartment number for the app on this server: its"
    echo "address is http://<server-address>:<port> (with 80, just http://<server-address>)."
    echo "Press Enter to keep [$suggested]."
    while true; do
        answer=""
        # When piped from curl, the answer still comes from the keyboard.
        # With no keyboard at all (run unattended), the suggestion is kept.
        if (: </dev/tty) 2>/dev/null; then
            read -r -p "Port for Airwave Archive [$suggested]: " answer </dev/tty || answer=""
        elif [ "$keyboard" = yes ]; then
            keyboard=no
        else
            fail "port $suggested can't be used, and there's no keyboard to ask for another."
        fi
        answer="${answer:-$suggested}"
        if ! [[ "$answer" =~ ^[1-9][0-9]{0,4}$ ]] || [ "$answer" -gt 65535 ]; then
            echo "A port is a number from 1 to 65535."
        elif port_taken "$answer"; then
            echo "Another program is using port $answer. Please choose a different one."
        else
            break
        fi
    done
    PORT="$answer"
    printf '# Written by install.sh. Run it again to change the port.\nAIRWAVE_PORT=%s\n' "$PORT" > "$APP/.env"
}

start_app() {
    say "Building and starting the app (the first time takes a few minutes)"
    (cd "$APP" && sudo docker compose up -d --build --quiet-pull)
    printf 'Waiting for it to answer'
    for _ in $(seq 60); do
        if curl -fs "http://localhost:$PORT/health" >/dev/null 2>&1; then
            echo
            return
        fi
        printf '.'
        sleep 2
    done
    echo
    fail "the app didn't start. See what it said with:  cd $APP && sudo docker compose logs --tail 50"
}

finish() {
    local address shown=":$PORT"
    address=$(hostname -I 2>/dev/null | awk '{print $1}')
    [ "$PORT" != 80 ] || shown=""          # browsers use 80 by themselves
    say "Airwave Archive is running"
    echo "Open it in a browser on another computer:"
    echo "    http://${address:-<server-address>}$shown"
    if command -v tailscale >/dev/null && tailscale ip -4 >/dev/null 2>&1; then
        echo "or over Tailscale:"
        echo "    http://$(tailscale ip -4 | head -1)$shown"
    fi
    echo
    if [ -n "$OLD_PORT" ] && [ "$OLD_PORT" != "$PORT" ]; then
        echo
        echo "The port changed from $OLD_PORT to $PORT. Feeds already added to a podcast app"
        echo "use the old address: add each one again from its QR code on the Feeds page."
    fi
    echo
    echo "Put recordings in $FOLDERS/library and audiobooks in $FOLDERS/audiobooks,"
    echo "or upload them in the app's Inbox. Back up $FOLDERS/data: it holds your edits."
    echo "To update later, or change the port, run the same command again."
}

main() {
    check_machine
    make_folders
    install_docker
    get_app
    choose_port
    start_app
    finish
}

# Everything runs from here, so a download cut off halfway runs nothing.
main "$@"
