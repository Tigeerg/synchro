FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Legacy Office converters: antiword (.doc) and catdoc (.xls/.ppt). They run as
# short-lived subprocesses with the extractor's rlimits; the app image stays slim.
# espeak-ng provides espeak-ng-data used by the Piper TTS binary at runtime.
RUN apt-get update \
    && apt-get install -y --no-install-recommends antiword catdoc ca-certificates curl espeak-ng git \
    libcairo2 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --gid 10001 appuser \
    && useradd --uid 10001 --gid appuser --no-create-home --shell /usr/sbin/nologin appuser

# The named volume inherits this directory's ownership on first creation, so the
# unprivileged app user can write uploaded project files. /data/exports is the
# hidden SVG-export cache (BUG-022): ephemeral, not backed up.
RUN mkdir -p /data/workspace /data/bug_reports /data/exports \
    && chown -R appuser:appuser /data/workspace /data/bug_reports /data/exports

# Piper TTS: the Linux x86_64 release plus the Russian Dmitri medium voice are
# fetched during the build so the runtime needs no network and no Python
# dependencies (piper is invoked as a subprocess). Downloads retry on transient
# failures; a missing/non-executable binary fails the build loudly.
RUN set -eux \
    && mkdir -p /opt/piper/voices \
    && curl -L --retry 5 --retry-delay 5 -o /tmp/piper.tar.gz \
         https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_linux_x86_64.tar.gz \
    && tar -xzf /tmp/piper.tar.gz -C /opt/piper --strip-components=1 \
    && rm /tmp/piper.tar.gz \
    && curl -L --retry 5 --retry-delay 5 -o /opt/piper/voices/ru_RU-dmitri-medium.onnx \
         "https://huggingface.co/rhasspy/piper-voices/resolve/main/ru/ru_RU/dmitri/medium/ru_RU-dmitri-medium.onnx?download=true" \
    && curl -L --retry 5 --retry-delay 5 -o /opt/piper/voices/ru_RU-dmitri-medium.onnx.json \
         "https://huggingface.co/rhasspy/piper-voices/resolve/main/ru/ru_RU/dmitri/medium/ru_RU-dmitri-medium.onnx.json?download=true" \
    && test -x /opt/piper/piper \
    && /opt/piper/piper --help >/dev/null \
    && chmod -R a+rX /opt/piper

COPY pyproject.toml ./
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./
COPY docker-entrypoint.sh ./

RUN pip install . \
    && chmod +x /app/docker-entrypoint.sh

USER appuser

EXPOSE 8000

ENTRYPOINT ["/app/docker-entrypoint.sh"]
