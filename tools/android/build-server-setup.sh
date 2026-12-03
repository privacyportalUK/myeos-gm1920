#!/bin/bash
# Sets up a LineageOS 24.0 build for MyeOS Android (OnePlus 7 Pro 5G, guacamoleg) on an Ubuntu 24.04 server.
# Run as root on the server, from a copy of tools/android (the manifest is read from next to this script):
#
#   build-server-setup.sh setup    packages, the build user, ccache
#   build-server-setup.sh init     repo init (shallow) and the local manifest
#   build-server-setup.sh sync     repo sync in the background (systemd unit myeos-lineage-sync)
#   build-server-setup.sh swap     more swap (zram 16 GB + a 32 GB file) until the next restart: run before building
#   build-server-setup.sh build [MODULE...]  after the sync, build.sh (systemd unit myeos-lineage-build): m bacon,
#                                  or only the modules named (a quicker check of MyeOS's own parts)
#   build-server-setup.sh status   what the sync and the build are doing, and the disk
#
# Everything goes in the build user's home; nothing else on the server is touched. Each step can be run again.
set -euo pipefail

BUILD_USER=${BUILD_USER:-myeos}
BUILD_HOME=/home/$BUILD_USER
TOP=${TOP:-$BUILD_HOME/lineage}
BRANCH=${BRANCH:-lineage-24.0}
JOBS=${JOBS:-8}
CCACHE_SIZE=${CCACHE_SIZE:-120G}
KEY_COMMENT=${KEY_COMMENT:-myeos-android-build}   # this key from root's authorized_keys may log in as the build user
GIT_NAME=${GIT_NAME:-A Root Guy}
GIT_EMAIL=${GIT_EMAIL:-privacyportal@mail.com}
HERE="$(cd "$(dirname "$0")" && pwd)"
UNIT=myeos-lineage-sync
BUILD_UNIT=myeos-lineage-build

as_user() { runuser -u "$BUILD_USER" -- env HOME="$BUILD_HOME" "$@"; }

[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }

setup() {
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -q
    # LineageOS's build packages for Ubuntu 23.10 and later (ncurses 6 in place of 5)
    apt-get install -y -q --no-install-recommends \
        bc bison build-essential ccache curl flex g++-multilib gcc-multilib git git-lfs gnupg gperf imagemagick \
        lib32ncurses-dev lib32readline-dev lib32z1-dev libdw-dev libelf-dev libgnutls28-dev libncurses-dev \
        libsdl1.2-dev libssl-dev libxml2 libxml2-utils lz4 lzop pngcrush protobuf-compiler python3-protobuf \
        python-is-python3 rsync schedtool squashfs-tools xsltproc zip unzip zlib1g-dev e2fsprogs erofs-utils

    id "$BUILD_USER" >/dev/null 2>&1 || useradd -m -s /bin/bash "$BUILD_USER"
    install -d -m 700 -o "$BUILD_USER" -g "$BUILD_USER" "$BUILD_HOME/.ssh"
    if grep -q " $KEY_COMMENT\$" /root/.ssh/authorized_keys 2>/dev/null; then
        grep " $KEY_COMMENT\$" /root/.ssh/authorized_keys > "$BUILD_HOME/.ssh/authorized_keys"
        chown "$BUILD_USER:$BUILD_USER" "$BUILD_HOME/.ssh/authorized_keys"; chmod 600 "$BUILD_HOME/.ssh/authorized_keys"
    fi

    as_user git config --global user.name "$GIT_NAME"
    as_user git config --global user.email "$GIT_EMAIL"
    as_user git config --global color.ui false
    as_user git lfs install --skip-repo >/dev/null

    if ! grep -q '# myeos-android' "$BUILD_HOME/.profile"; then
        cat >> "$BUILD_HOME/.profile" <<EOF

# myeos-android: the LineageOS build's compiler cache
export USE_CCACHE=1
export CCACHE_EXEC=/usr/bin/ccache
export CCACHE_DIR=$BUILD_HOME/.ccache
EOF
    fi
    as_user env CCACHE_DIR="$BUILD_HOME/.ccache" ccache -M "$CCACHE_SIZE" >/dev/null
    as_user env CCACHE_DIR="$BUILD_HOME/.ccache" ccache -o compression=true
    echo "setup done: user $BUILD_USER, ccache $CCACHE_SIZE"
}

init() {
    as_user mkdir -p "$TOP"
    cd "$TOP"
    # Shallow (one commit a project): about half the disk and download of a full history
    as_user repo init -u https://github.com/LineageOS/android.git -b "$BRANCH" --git-lfs --depth=1 --no-clone-bundle
    as_user mkdir -p "$TOP/.repo/local_manifests"
    install -m 644 -o "$BUILD_USER" -g "$BUILD_USER" "$HERE/local_manifests/myeos-guacamoleg.xml" "$TOP/.repo/local_manifests/"
    echo "init done: $TOP on $BRANCH"
}

sync() {
    if systemctl is-active -q "$UNIT"; then echo "already syncing"; return; fi
    systemctl reset-failed "$UNIT" 2>/dev/null || true
    systemd-run --unit="$UNIT" --uid="$BUILD_USER" --gid="$BUILD_USER" -p WorkingDirectory="$TOP" \
        -p Nice=5 -p IOSchedulingClass=best-effort -p IOSchedulingPriority=6 --setenv=HOME="$BUILD_HOME" \
        /bin/bash -c "repo sync -c -j$JOBS --no-tags --no-clone-bundle --optimized-fetch --retry-fetches=3 \
            > $BUILD_HOME/sync.log 2>&1 && echo SYNC-DONE >> $BUILD_HOME/sync.log"
    echo "sync started: systemctl status $UNIT; log $BUILD_HOME/sync.log"
}

swap() {
    # LineageOS 24's analysis step (soong_build) took 54 GB of this server's 62 GB and filled its 8 GB of swap.
    # Adds compressed swap in RAM (zram, used first) and a swap file on disk, until the next restart only.
    local f=/swap-myeos-build
    if ! swapon --show=NAME --noheadings | grep -q zram; then
        modprobe zram num_devices=1
        local d; d=$(zramctl --find --size 16G --algorithm zstd)
        mkswap -q "$d"; swapon -p 100 "$d"
    fi
    if ! swapon --show=NAME --noheadings | grep -qx "$f"; then
        [ -f "$f" ] || { fallocate -l 32G "$f"; chmod 600 "$f"; mkswap -q "$f"; }
        swapon -p -5 "$f"
    fi
    swapon --show
}

build() {
    # Waits for the sync (and runs it once more if it did not finish), then tools/android/build.sh as the build
    # user, from its own copy of these tools. Log: ~/build.log; unit myeos-lineage-build.
    if systemctl is-active -q "$BUILD_UNIT"; then echo "already building"; return; fi
    systemctl reset-failed "$BUILD_UNIT" 2>/dev/null || true
    as_user rm -rf "$BUILD_HOME/myeos-android-tools"
    cp -r "$HERE" "$BUILD_HOME/myeos-android-tools"; chown -R "$BUILD_USER:$BUILD_USER" "$BUILD_HOME/myeos-android-tools"
    systemd-run --unit="$BUILD_UNIT" --uid="$BUILD_USER" --gid="$BUILD_USER" -p WorkingDirectory="$TOP" \
        -p Nice=5 --setenv=HOME="$BUILD_HOME" --setenv=JOBS="$JOBS" --setenv=MODULES="$*" \
        --setenv=USE_CCACHE=1 --setenv=CCACHE_EXEC=/usr/bin/ccache --setenv=CCACHE_DIR="$BUILD_HOME/.ccache" \
        /bin/bash -c "while systemctl is-active -q $UNIT; do sleep 60; done
            if ! grep -q SYNC-DONE $BUILD_HOME/sync.log; then
                repo sync -c -j4 --no-tags --no-clone-bundle --optimized-fetch --retry-fetches=3 \
                    >> $BUILD_HOME/sync.log 2>&1 || { echo 'sync failed twice' > $BUILD_HOME/build.log; exit 1; }
            fi
            exec $BUILD_HOME/myeos-android-tools/build.sh $TOP $BUILD_HOME/stock-b > $BUILD_HOME/build.log 2>&1"
    echo "build queued: systemctl status $BUILD_UNIT; log $BUILD_HOME/build.log"
}

status() {
    printf 'build: '; systemctl show -p ActiveState -p SubState -p ExecMainStatus "$BUILD_UNIT" 2>/dev/null | tr '\n' ' '; echo
    tail -n 3 "$BUILD_HOME/build.log" 2>/dev/null || true
    printf 'sync: '
    systemctl show -p ActiveState -p SubState -p ExecMainStatus "$UNIT" 2>/dev/null | tr '\n' ' '; echo
    tail -c 600 "$BUILD_HOME/sync.log" 2>/dev/null | tr '\r' '\n' | tail -3; echo
    du -sh "$TOP" 2>/dev/null; df -h "$BUILD_HOME" | tail -1
}

case "${1:-}" in
    setup|init|sync|swap|status) "$1" ;;
    build) shift; build "$@" ;;
    *) sed -n '2,13p' "$0"; exit 1 ;;
esac
