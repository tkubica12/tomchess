# syntax=docker/dockerfile:1.7
# One image for the API (default command) and the analysis worker (python -m tomchess.worker).

FROM python:3.13-slim AS assets
# Stockfish 19 (GPL-3.0), official release build.
ADD --checksum=sha256:9defc0d4e55d49c65a6d042f3e571a39fcea499ade6dbe741b53b8c65e03611f \
    https://github.com/official-stockfish/Stockfish/releases/download/sf_19/stockfish-linux-x86-64-universal.tar.gz \
    /tmp/stockfish.tar.gz
RUN mkdir -p /opt/stockfish \
 && tar -xzf /tmp/stockfish.tar.gz -C /tmp \
 && install -m 0755 /tmp/stockfish/stockfish-linux-x86-64-universal /opt/stockfish/stockfish \
 && install -m 0644 /tmp/stockfish/Copying.txt /opt/stockfish/COPYING.txt
# Maia-3 5M weights (CSSLab), pinned revision.
ADD --checksum=sha256:ba14208b2992d85502f5fb501934abf6aaaeb355e9f3fdf90e326911f562524f \
    https://huggingface.co/UofTCSSLab/Maia3-5M/resolve/b6559de2398d7140b985f28fd2c19fb5e47ddabe/maia3-5m.pt \
    /opt/maia/maia3-5m.pt
RUN chmod 0644 /opt/maia/maia3-5m.pt

FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    STOCKFISH_PATH=/opt/stockfish/stockfish \
    MAIA_CHECKPOINT=/opt/maia/maia3-5m.pt \
    HF_HUB_OFFLINE=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch==2.15.0 \
 && pip install -r requirements.txt

COPY --from=assets /opt/stockfish /opt/stockfish
COPY --from=assets /opt/maia /opt/maia
COPY tomchess ./tomchess

ARG SOURCE_REVISION=""
ENV SOURCE_REVISION=${SOURCE_REVISION}

RUN useradd --system --uid 10001 --no-create-home tomchess
USER 10001
EXPOSE 8000
CMD ["uvicorn", "tomchess.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--timeout-keep-alive", "75"]
