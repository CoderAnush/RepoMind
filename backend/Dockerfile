# Build Stage
FROM python:3.11-slim as builder

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    git \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Run Stage
FROM python:3.11-slim as runner

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    git \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user and group
RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser


COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . /app
RUN chown -R appuser:appgroup /app

# Adjust permissions
# Adjust permissions – already handled earlier

ENV PATH=/usr/local/bin:$PATH
ENV PYTHONUNBUFFERED=1

EXPOSE 8000

# Health check – use Python to hit the /health endpoint
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD ["python", "-c", "import urllib.request, sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/health').status == 200 else 1)"]

# Use non-root user
USER appuser

# Start server with proxy headers support
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
