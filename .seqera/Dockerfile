# ---------------------------------------------------------------
# 1) Multi-stage build: Pull the connect-client binary
# ---------------------------------------------------------------
ARG CONNECT_CLIENT_VERSION=0.15
FROM public.cr.seqera.io/platform/connect-client:${CONNECT_CLIENT_VERSION} AS connect

# Final image
FROM ubuntu:24.04

# Just for the automation at Seqera
LABEL org.opencontainers.image.source="https://github.com/seqeralabs/custom-studios-examples"

ENV DEBIAN_FRONTEND=noninteractive
ENV TERM=xterm-256color

RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        bash \
        ca-certificates \
        curl \
        git \
        less \
        vim-tiny && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

# Studios run linux/amd64; arm64 is supported for local testing on ARM hosts.
ARG TARGETARCH

# Install Rex from its public release archive, pinned by commit and checksum.
# List releases with: curl -fsS https://blob.superlogical.com/api/releases/rex/preview
ARG REX_CHANNEL=preview
ARG REX_COMMIT=f70df2eaf1be2cf7ad83a000252f920a7c23819d
ARG REX_SHA256_AMD64=3b595b12a6be32b050ffae19f4c4c28c38521dd3762f98e17bb97e2afd07b653
ARG REX_SHA256_ARM64=ad2729edfdc4297cf90eeec8fe58dd2762278a04712babe63a1692dcc9d4259a
RUN case "${TARGETARCH}" in arm64) arch=arm64 sha="${REX_SHA256_ARM64}" ;; amd64) arch=amd64 sha="${REX_SHA256_AMD64}" ;; *) echo "Unsupported architecture: ${TARGETARCH}" >&2; exit 1 ;; esac && \
    curl -fsSL -o /tmp/rex.tar.gz \
        "https://blob.superlogical.com/download/rex/${REX_CHANNEL}/${REX_COMMIT}/rex-linux-${arch}.tar.gz" && \
    echo "${sha}  /tmp/rex.tar.gz" | sha256sum -c - && \
    tar -xzf /tmp/rex.tar.gz -C /tmp rex && \
    install -m 0755 /tmp/rex /usr/local/bin/rex && \
    rm -f /tmp/rex.tar.gz /tmp/rex

COPY start-rex-studio.sh /usr/local/bin/start-rex-studio.sh
RUN chmod +x /usr/local/bin/start-rex-studio.sh

# Add connect-client version label to image for supported capabilties tracking
ARG CONNECT_CLIENT_VERSION
LABEL io.seqera.connect.version="${CONNECT_CLIENT_VERSION}"

# Copy Connect binary and install dependencies
COPY --from=connect /usr/bin/connect-client /usr/bin/connect-client
RUN /usr/bin/connect-client --install

# Set connect as the entrypoint
ENTRYPOINT ["/usr/bin/connect-client", "--entrypoint"]

# Serve Rex directly on Connect's tool port, retaining its local Unix socket.
CMD ["/usr/local/bin/start-rex-studio.sh"]
