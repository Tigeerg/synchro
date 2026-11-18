FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SANDBOX_PORT=8090

WORKDIR /app

# git + pytest support the code-mode cycle (C1): a workspace can be a git repo
# and its Python tests can be run. Both are only reachable through the runner's
# strict /exec allowlist (no shell), still running as the non-root sandbox user.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git bubblewrap \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir pytest==8.3.4

# Non-root, no home, no shell: the container only runs the stdlib runner.
RUN groupadd --gid 10002 sandbox \
    && useradd --uid 10002 --gid sandbox --no-create-home --shell /usr/sbin/nologin sandbox

COPY server.py /app/server.py

USER sandbox

EXPOSE 8090

HEALTHCHECK --interval=15s --timeout=3s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8090/health', timeout=2)"

ENTRYPOINT ["python", "/app/server.py"]
