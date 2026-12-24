#!/usr/bin/env bash
# Start the desktop profile's SSH server. Runs as root with only the capabilities that
# scripts/dev/desktop grants. Reads DESKTOP_PUBLIC_KEY and DESKTOP_WORKSPACE.
set -euo pipefail
umask 022

fail() {
	echo "desktop-entrypoint: $1" >&2
	exit 1
}

key=${DESKTOP_PUBLIC_KEY:?desktop-entrypoint: DESKTOP_PUBLIC_KEY is not set}
workspace=${DESKTOP_WORKSPACE:?desktop-entrypoint: DESKTOP_WORKSPACE is not set}
uid=$(id -u vscode)

owner=$(stat -c %u "$workspace")
[[ $owner == "$uid" ]] ||
	fail "wrong owner: $workspace belongs to UID $owner, the session user is $uid"
home=~vscode
owner=$(stat -c %u "$home")
[[ $owner == "$uid" ]] ||
	fail "wrong owner: $home belongs to UID $owner, the session user is $uid"

printf '%s\n' "$key" >/run/workflow-desktop/authorized_keys
chmod 0644 /run/workflow-desktop/authorized_keys

# The host key lives in this clone's volume and is generated once.
host_key=/etc/ssh/hostkeys/ssh_host_ed25519_key
if [[ ! -f $host_key ]]; then
	ssh-keygen -q -t ed25519 -N '' -C workflow-desktop -f "$host_key"
fi

address=$(hostname -i)
[[ $address =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] ||
	fail "expected one bridge address, got '$address'"
exec /usr/sbin/sshd -D -e -f /etc/ssh/workflow_sshd_config -o "ListenAddress=$address"
