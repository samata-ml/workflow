#!/usr/bin/env bash
# Load the default-deny egress policy into the network namespace that the workload will join,
# then give up every capability. Runs as root with NET_ADMIN for the rules and SETPCAP, SETUID
# and SETGID for the drop. Reads PROXY_ADDRESS and PROXY_PORT.
set -euo pipefail

address=${PROXY_ADDRESS:?workflow-guard: PROXY_ADDRESS is not set}
port=${PROXY_PORT:?workflow-guard: PROXY_PORT is not set}
[[ $address =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ && $port =~ ^[0-9]+$ ]] || {
	echo "workflow-guard: invalid proxy endpoint" >&2
	exit 1
}

# Docker's embedded resolver on 127.0.0.11 is refused before loopback is allowed.
nft -f - <<RULES
table ip workflow_v4 {
	chain output {
		type filter hook output priority 0; policy drop;
		ip daddr 127.0.0.11 drop
		oifname "lo" accept
		ip daddr $address tcp dport $port accept
	}
}
table ip6 workflow_v6 {
	chain output {
		type filter hook output priority 0; policy drop;
		oifname "lo" ip6 daddr ::1 accept
	}
}
RULES

touch /run/workflow-guard/ready
exec setpriv --reuid=65534 --regid=65534 --clear-groups --inh-caps=-all --bounding-set=-all \
	sleep infinity
