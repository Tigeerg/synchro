FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SANDBOX_PORT=8090

WORKDIR /app

# git + pytest support the code-mode cycle (C1): a workspace can be a git repo
# and its Python tests can be run. Both are only reachable through the runner's
# strict /exec allowlist (no shell).
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir pytest==8.3.4

COPY server.py /app/server.py

# The runner starts as root only to allocate a per-chat UID and to chown that
# chat's workspace. Every user script/command runs after setuid to that UID, so
# one workspace (0700, own UID) cannot be read by another. The container has no
# shell for login, no internet, and only SETUID/SETGID/CHOWN/DAC_OVERRIDE/FOWNER
# capabilities (see docker-compose.yml).
EXPOSE 8090

HEALTHCHECK --interval=15s --timeout=3s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8090/health', timeout=2)"

ENTRYPOINT ["python", "/app/server.py"]
