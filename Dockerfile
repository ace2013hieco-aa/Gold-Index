FROM python:3.12.10-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Copy only what the prototype needs; see .dockerignore for excluded local
# state (runtime databases/logs, exports, screenshots, git metadata).
COPY --chown=10001:10001 . .

# Run as an unprivileged dedicated user. Create writable state directories
# after COPY so the non-root container can persist the live/simulated stores.
RUN groupadd --system --gid 10001 gsi \
    && useradd --system --uid 10001 --gid gsi --home-dir /app --shell /usr/sbin/nologin gsi \
    && mkdir -p /app/runtime /app/exports/live /app/exports/simulated \
    && chown -R gsi:gsi /app/runtime /app/exports
USER 10001:10001

# Live by default: polls Gold-API.com and stores data under /app/runtime.
# The process listens on 0.0.0.0 inside the container so Docker port
# publishing can reach it. Publish the host port on loopback only, e.g.
#   docker run --rm -p 127.0.0.1:8765:8765 -v gsi-step0a-runtime:/app/runtime gsi-step0a:0.1.0
# Do not publish to 0.0.0.0 on untrusted networks; the API is unauthenticated.
EXPOSE 8765
VOLUME ["/app/runtime"]

CMD ["python", "run.py", "run", "--host", "0.0.0.0", "--port", "8765"]
