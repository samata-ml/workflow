#!/usr/bin/env bash
# Bootstrap the toolchain inside the Debian base image during `docker build`.
# Usage: install-toolchain.sh <locked|resolve> <linux/amd64|linux/arm64>
# Installs CA certificates and python3 from the recorded Debian snapshot with signature
# verification, then hands over to install_toolchain.py.
set -euo pipefail
umask 022

if [[ $# -ne 2 ]]; then
	echo "install-toolchain: usage: install-toolchain.sh <locked|resolve> <platform>" >&2
	exit 2
fi
mode=$1
platform=$2
case $mode in
locked | resolve) ;;
*)
	echo "install-toolchain: unknown TOOLCHAIN_MODE: $mode" >&2
	exit 2
	;;
esac
if [[ -z $platform ]]; then
	echo "install-toolchain: TARGETPLATFORM is empty; build with BuildKit (check 'docker buildx version'), see docs/dev-containers.md" >&2
	exit 2
fi
case $platform in
linux/amd64 | linux/arm64) ;;
*)
	echo "install-toolchain: unknown platform: $platform" >&2
	exit 2
	;;
esac
if [[ "linux/$(dpkg --print-architecture)" != "$platform" ]]; then
	echo "install-toolchain: image architecture does not match $platform" >&2
	exit 1
fi
snapshot=${DEBIAN_SNAPSHOT:?install-toolchain: DEBIAN_SNAPSHOT is not set}
here=$(cd "$(dirname "$0")" && pwd)
export DEBIAN_FRONTEND=noninteractive

# Recorded before anything is installed, so the report lists what this build added.
dpkg-query -W -f '${db:Status-Status}\t${Package}\t${Version}\n' >"$here/base-packages.tsv"

write_sources() {
	local scheme=$1
	local archive=$scheme://snapshot.debian.org/archive
	local keyring=/usr/share/keyrings/debian-archive-keyring.pgp
	cat >/etc/apt/sources.list.d/debian.sources <<SOURCES
Types: deb
URIs: $archive/debian/$snapshot
Suites: trixie trixie-updates
Components: main
Signed-By: $keyring
Check-Valid-Until: no

Types: deb
URIs: $archive/debian-security/$snapshot
Suites: trixie-security
Components: main
Signed-By: $keyring
Check-Valid-Until: no
SOURCES
}

update() {
	apt-get update -o APT::Update::Error-Mode=any
}

: >/etc/apt/sources.list
# The base image has no CA certificates: fetch them over signed HTTP, then use HTTPS.
write_sources http
update
apt-get install --yes --no-install-recommends ca-certificates
write_sources https
update
apt-get install --yes --no-install-recommends python3

arguments=(
	"--$mode"
	--inputs "$here/toolchain.inputs.json"
	--platform "$platform"
	--snapshot "$snapshot"
	--baseline "$here/base-packages.tsv"
	--report /usr/local/share/workflow-toolchain/report.json
)
if [[ $mode == locked ]]; then
	arguments+=(--lock "$here/toolchain.lock.json")
fi
python3 -I -B "$here/install_toolchain.py" "${arguments[@]}"

apt-get clean
find /var/lib/apt/lists -mindepth 1 -delete
