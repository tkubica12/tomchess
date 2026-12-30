# syntax=docker/dockerfile:1.7
# The public standalone target and private API/Job target share no Maia weight layers.

FROM python:3.13-slim AS stockfish
# Stockfish 19 (GPL-3.0), official release build.
ADD --checksum=sha256:9defc0d4e55d49c65a6d042f3e571a39fcea499ade6dbe741b53b8c65e03611f \
    https://github.com/official-stockfish/Stockfish/releases/download/sf_19/stockfish-linux-x86-64-universal.tar.gz \
    /tmp/stockfish.tar.gz
RUN mkdir -p /opt/stockfish \
 && tar -xzf /tmp/stockfish.tar.gz -C /tmp \
 && install -m 0755 /tmp/stockfish/stockfish-linux-x86-64-universal /opt/stockfish/stockfish \
 && install -m 0644 /tmp/stockfish/Copying.txt /opt/stockfish/COPYING.txt

FROM python:3.13-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    STOCKFISH_PATH=/opt/stockfish/stockfish \
    HF_HUB_OFFLINE=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch==2.15.0 \
 && pip install -r requirements.txt

COPY --from=stockfish /opt/stockfish /opt/stockfish
COPY tomchess ./tomchess

ARG SOURCE_REVISION=""
ENV SOURCE_REVISION=${SOURCE_REVISION}

RUN useradd --system --uid 10001 --no-create-home tomchess
EXPOSE 8000

FROM runtime AS standalone
COPY --from=notices /LICENSE /app/LICENSE
# Ship the corresponding source, scripts and attribution from the exact Stockfish release archive.
COPY --from=stockfish /tmp/stockfish/src /opt/stockfish/src
COPY --from=stockfish /tmp/stockfish/scripts /opt/stockfish/scripts
COPY --from=stockfish /tmp/stockfish/AUTHORS /tmp/stockfish/README.md /opt/stockfish/
COPY standalone.py .
ENV FRONTEND_ORIGIN=http://localhost:8080 \
    LOCAL_DATA_FILE=/data/tomchess.json \
    MAIA_CHECKPOINT=/models/maia3-5m.pt
RUN install -d -m 0700 -o 10001 /data /models
USER 10001
HEALTHCHECK --interval=15s --start-period=2m --start-interval=2s --timeout=5s \
    CMD ["python", "-c", "import json,sys,urllib.request as r; req=r.Request('http://127.0.0.1:8000/api/ready?wait=0',headers={'Host':'localhost:8080'}); sys.exit(not json.load(r.urlopen(req,timeout=3))['ready'])"]
CMD ["uvicorn", "standalone:create_local_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers", "--no-access-log"]

# Private ACR only. Both the API and the queue worker load from this read-only file offline.
FROM runtime AS production
ENV MAIA_CHECKPOINT=/opt/maia/maia3-5m.pt
RUN mkdir /opt/maia && python -m tomchess.engines.checkpoint && chmod 0444 "$MAIA_CHECKPOINT"
USER 10001
CMD ["uvicorn", "tomchess.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--timeout-keep-alive", "75"]
