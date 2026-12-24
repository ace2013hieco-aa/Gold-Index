FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Copy only what the prototype needs; see .dockerignore for excluded local
# state (runtime databases/logs, exports, screenshots, git metadata).
COPY . .

# Live by default: polls Gold-API.com and stores data under /app/runtime.
# The HTTP server binds 0.0.0.0 inside the container so the published port
# works; publish it to the host loopback only (see README).
EXPOSE 8765
VOLUME ["/app/runtime"]

CMD ["python", "run.py", "run", "--host", "0.0.0.0", "--port", "8765"]
