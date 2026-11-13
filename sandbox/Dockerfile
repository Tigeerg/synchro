FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SANDBOX_PORT=8090

WORKDIR /app

# Non-root, no home, no shell: the container only runs the stdlib runner.
RUN groupadd --gid 10002 sandbox \
    && useradd --uid 10002 --gid sandbox --no-create-home --shell /usr/sbin/nologin sandbox

COPY server.py /app/server.py

USER sandbox

EXPOSE 8090

HEALTHCHECK --interval=15s --timeout=3s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8090/health', timeout=2)"

ENTRYPOINT ["python", "/app/server.py"]
