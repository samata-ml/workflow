# SSH derivative of the locked base for the opt-in desktop profile (scripts/dev/desktop).
# BASE names the image the launcher has just built from devcontainer/base. OpenSSH comes from
# the Debian snapshot that the base already points at, with signature verification.
ARG BASE=workflow-desktop-base
FROM ${BASE}

# The host user who owns the clone; the session user takes the same IDs.
ARG USER_UID=1000
ARG USER_GID=1000

RUN apt-get update -o APT::Update::Error-Mode=any \
	&& DEBIAN_FRONTEND=noninteractive apt-get install --yes --no-install-recommends \
		openssh-client openssh-server openssh-sftp-server \
	&& apt-get clean \
	&& find /var/lib/apt/lists -mindepth 1 -delete \
	&& rm -f /etc/ssh/ssh_host_*

# No password, but not locked: sshd refuses every login to a locked account.
RUN groupmod --non-unique --gid "${USER_GID}" vscode \
	&& usermod --non-unique --uid "${USER_UID}" --gid "${USER_GID}" --password '*' vscode \
	&& chown -R "${USER_UID}:${USER_GID}" /home/vscode \
	&& install -d -m 0700 /etc/ssh/hostkeys \
	&& install -d -m 0755 /run/sshd /run/workflow-desktop

COPY sshd_config /etc/ssh/workflow_sshd_config
COPY --chmod=0755 entrypoint.sh /usr/local/sbin/workflow-desktop-entrypoint

ENTRYPOINT ["/usr/local/sbin/workflow-desktop-entrypoint"]
