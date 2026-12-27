# Image for the unattended runner (scripts/dev/unattended): the guard, the proxy, the staging
# step and the workload all start from it. BASE names the image the launcher has just built
# from devcontainer/base. nftables comes from the Debian snapshot that the base already points
# at, with signature verification.
ARG BASE=workflow-unattended-base
FROM ${BASE}

RUN apt-get update -o APT::Update::Error-Mode=any \
	&& DEBIAN_FRONTEND=noninteractive apt-get install --yes --no-install-recommends nftables \
	&& apt-get clean \
	&& find /var/lib/apt/lists -mindepth 1 -delete \
	&& command -v nft setpriv

# A new volume mounted here starts with this ownership.
RUN install -d -o vscode -g vscode -m 0755 /workspace \
	&& install -d -m 0755 /usr/local/lib/workflow-unattended /run/workflow-guard

COPY --chmod=0644 config.json proxy.py probe.py /usr/local/lib/workflow-unattended/
COPY --chmod=0755 guard.sh /usr/local/sbin/workflow-guard
COPY --chmod=0755 stage.sh /usr/local/bin/workflow-stage

USER vscode
WORKDIR /workspace
