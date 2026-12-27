# Common toolchain base for the workflow Dev Containers. The FROM reference and the
# DEBIAN_SNAPSHOT default repeat toolchain.inputs.json; the contract test keeps them equal.
FROM docker.io/library/debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979

ARG DEBIAN_SNAPSHOT=20261221T000000Z
# `locked` installs toolchain.lock.json; `resolve` installs the inputs and reports the pins.
ARG TOOLCHAIN_MODE=locked
ARG TARGETPLATFORM

# The wildcard copies the inputs and, when present, the lock.
COPY toolchain.*.json install-toolchain.sh install_toolchain.py /opt/workflow-toolchain/

RUN bash /opt/workflow-toolchain/install-toolchain.sh "${TOOLCHAIN_MODE}" "${TARGETPLATFORM}"

RUN useradd --create-home --shell /bin/bash vscode
