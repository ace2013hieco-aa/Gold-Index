FROM python:3.12.10-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Copy only what the prototype needs; see .dockerignore for excluded local
# state (runtime databases/logs, exports, screenshots, generated archives,
# git metadata). Committed sample archives under data/sample/ are included.
COPY --chown=10001:10001 . .

# Run as an unprivileged dedicated user. Create writable state directories
# after COPY so the non-root container can persist the live/simulated stores
# and the permanent daily research archives.
RUN groupadd --system --gid 10001 gsi \
    && useradd --system --uid 10001 --gid gsi --home-dir /app --shell /usr/sbin/nologin gsi \
    && mkdir -p /app/runtime /app/exports/live /app/exports/simulated \
        /app/data/daily /app/data/simulated/daily \
    && chown -R gsi:gsi /app/runtime /app/exports /app/data
USER 10001:10001

# Live by default: polls Gold-API.com and stores data under /app/runtime.
# Daily archives are written under /app/data. Mount both volumes so a --rm
# container recreation cannot erase research evidence:
#   docker run --rm -p 127.0.0.1:8765:8765 \
#     -v gsi-step0a-runtime:/app/runtime \
#     -v gsi-step0a-data:/app/data \
#     gsi-step0a:0.1.0
# Do not publish to 0.0.0.0 on untrusted networks; the API is unauthenticated.
EXPOSE 8765
VOLUME ["/app/runtime", "/app/data"]

CMD ["python", "run.py", "run", "--host", "0.0.0.0", "--port", "8765"]
