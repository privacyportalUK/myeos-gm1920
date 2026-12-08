#!/bin/sh
# Build MyeOS's packages on a build server and fetch them (tools/packages/README.md).
#
#   build.sh HOST [PACKAGE...]     HOST is what ssh is given, a root login on an x86_64 Linux server
#
# With no PACKAGE, the nine MyeOS packages. Run on the computer that has this repository. It
#   1. copies this repository's pmaports/ to the server;
#   2. the first time, sets up pmbootstrap there (a pinned release, cloned from postmarketOS's GitLab,
#      with its defaults: channel edge) in one folder, /root/myeos-pmos (MYEOS_PMOS_DIR for another);
#      nothing else on the server is touched, and no system package is installed;
#   3. puts the package folders into pmbootstrap's pmaports and builds each PACKAGE for aarch64;
#   4. fetches the packages, their index and the public key they are signed with to
#      ../myeos-packages/DATE/ beside the repository (packages are not kept in it).
#
# SSH_OPTS: more options for ssh and scp (a key: SSH_OPTS="-i ~/.ssh/key").
# pmbootstrap runs as root there (--as-root), as it did on the first build machine.
set -eu
HOST=${1:?usage: build.sh HOST [PACKAGE...]}
shift
[ $# -gt 0 ] || set -- myeos-security myeos-power myeos-modem myeos-5g myeos-camera myeos-branding myeos-slot myeos-boost myeos-call-audio
REPO=$(cd "$(dirname "$0")/../.." && pwd)
OUT=${OUT:-$REPO/../myeos-packages/$(date +%Y-%m-%d)}
D=${MYEOS_PMOS_DIR:-/root/myeos-pmos}	# on the server
PMB_VERSION=3.13.0
# shellcheck disable=SC2086
remote() { ssh -o BatchMode=yes ${SSH_OPTS:-} "$HOST" "$@"; }

echo "== this repository's pmaports to $HOST:$D/src"
# COPYFILE_DISABLE and --no-xattrs: macOS's tar would add a ._ file beside every file
(cd "$REPO" && COPYFILE_DISABLE=1 tar --no-xattrs -czf - pmaports 2> /dev/null || tar -czf - pmaports) |
	remote "rm -rf $D/src && mkdir -p $D/src && tar -xzf - -C $D/src 2> /dev/null"

remote "D=$D PMB_VERSION=$PMB_VERSION sh -s -- $*" <<'REMOTE'
set -eu
cd "$D"
if [ ! -x pmb ]; then
	echo "== first run: pmbootstrap $PMB_VERSION into $D"
	[ -d pmbootstrap ] || git -c advice.detachedHead=false clone -q --depth 1 -b "$PMB_VERSION" \
		https://gitlab.postmarketos.org/postmarketOS/pmbootstrap.git
	# every question answered with its default, but for the first two: the work folder and where
	# pmaports is cloned to, both inside $D (pmbootstrap would put pmaports in root's home). Without
	# --aports here: pmbootstrap refuses a pmaports folder that is not there yet.
	printf '%s\n%s\n' "$D/work" "$D/pmaports" > init.answers
	yes '' | head -n 200 >> init.answers
	python3 "$D/pmbootstrap/pmbootstrap.py" --as-root -c "$D/pmbootstrap.cfg" -w "$D/work" init \
		< init.answers > init.log 2>&1 || { tail -n 20 init.log; exit 1; }
	[ -d "$D/pmaports/main" ] || { echo "pmaports was not cloned to $D/pmaports: see $D/init.log"; exit 1; }
	printf '#!/bin/sh\nexec python3 %s/pmbootstrap/pmbootstrap.py --as-root -c %s/pmbootstrap.cfg -w %s/work -p %s/pmaports "$@"\n' \
		"$D" "$D" "$D" "$D" > pmb
	chmod +x pmb
fi
for p in "$@"; do
	src=$(ls -d "src/pmaports/main/$p" "src/pmaports/device/testing/$p" "src/pmaports/temp/$p" \
		"src/pmaports/extra-repos/systemd/$p" 2> /dev/null | head -n 1)
	[ -n "$src" ] || { echo "$p: not in this repository's pmaports"; exit 1; }
	dst=pmaports/${src#src/pmaports/}
	rm -rf "$dst"
	cp -r "$src" "$dst"
done
rc=0
for p in "$@"; do
	if ./pmb -y build --arch aarch64 "$p" > "build-$p.log" 2>&1; then
		echo "built   $p"
	else
		rc=1
		echo "FAILED  $p (the server's $D/build-$p.log; the build's own output is in $D/work/log.txt):"
		sed 's/\x1b\[[0-9;]*m//g' "build-$p.log" | grep -v '^\s*$' | tail -n 6
	fi
done
exit $rc
REMOTE

mkdir -p "$OUT"
# shellcheck disable=SC2086
scp -q -o BatchMode=yes ${SSH_OPTS:-} "$HOST:$D/work/packages/edge/aarch64/*.apk" \
	"$HOST:$D/work/packages/edge/aarch64/APKINDEX.tar.gz" "$HOST:$D/work/config_abuild/*.rsa.pub" "$OUT/"
echo "== fetched to $OUT:"
ls "$OUT" | sed 's/^/   /'
