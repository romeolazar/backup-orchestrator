FROM python:3.12-slim-bookworm

ARG TARGETARCH
RUN apt-get update \
 && apt-get install -y --no-install-recommends rsync cifs-utils nfs-common smbclient openssh-client sshpass sshfs curl unzip ca-certificates tzdata procps \
 && rm -rf /var/lib/apt/lists/*

# Current rclone release (Debian's is too old for bisync conflict handling)
RUN set -eux; \
    arch="${TARGETARCH:-$(dpkg --print-architecture)}"; \
    curl -fsSL -o /tmp/rclone.zip "https://downloads.rclone.org/rclone-current-linux-${arch}.zip"; \
    unzip -j /tmp/rclone.zip '*/rclone' -d /usr/local/bin; \
    chmod 0755 /usr/local/bin/rclone; rm /tmp/rclone.zip; rclone version | head -1

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY tests ./tests

ENV BO_DATA=/data BO_MOUNT_ROOT=/mnt/src PYTHONUNBUFFERED=1 TZ=UTC
VOLUME ["/data"]
EXPOSE 8787
HEALTHCHECK --interval=30s --timeout=5s CMD curl -fsS http://127.0.0.1:8787/api/health || exit 1
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${BO_PORT:-8787}"]
