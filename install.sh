#!/usr/bin/env bash
# Install (or update) Airwave Archive on an Ubuntu server, in one go:
#
#   curl -fsSL https://raw.githubusercontent.com/cainram/airwave-archive/main/install.sh | bash
#
# It does what docs/INSTALL.md does by hand: makes the app's folders in
# /srv/airwave, installs Docker (from Docker's own source) if it isn't
# there, downloads the app into ~/airwave-archive, and starts it.
# Running it again on a machine that has the app updates it; it never
# touches your recordings, audiobooks or the app's database.
#
# Run it as your everyday user (not root): it asks for your password
# (sudo) for the steps that need it.

set -euo pipefail

FOLDERS=/srv/airwave
APP="$HOME/airwave-archive"
REPO=https://github.com/cainram/airwave-archive.git
PORT=8000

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
    local address
    address=$(hostname -I 2>/dev/null | awk '{print $1}')
    say "Airwave Archive is running"
    echo "Open it in a browser on another computer:"
    echo "    http://${address:-<server-address>}:$PORT"
    if command -v tailscale >/dev/null && tailscale ip -4 >/dev/null 2>&1; then
        echo "or over Tailscale:"
        echo "    http://$(tailscale ip -4 | head -1):$PORT"
    fi
    echo
    echo "Put recordings in $FOLDERS/library and audiobooks in $FOLDERS/audiobooks,"
    echo "or upload them in the app's Inbox. Back up $FOLDERS/data: it holds your edits."
    echo "To update later, run the same command again."
}

main() {
    check_machine
    make_folders
    install_docker
    get_app
    start_app
    finish
}

# Everything runs from here, so a download cut off halfway runs nothing.
main "$@"
