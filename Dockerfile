# Production Dockerfile for TV Guide ADK Agent
FROM python:3.11-slim

# Prevent Python from writing .pyc files and buffer outputs
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Calcutta

WORKDIR /app

# Install system dependencies including tzdata and ca-certificates
RUN apt-get update && apt-get install -y --no-install-recommends \
    tzdata \
    ca-certificates \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy and install python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application files
COPY . .

# Expose default HTTP port (Cloud Run sets PORT=8080)
EXPOSE 8080

# Run ADK Web server on 0.0.0.0 listening on PORT environment variable (default 8080)
CMD ["sh", "-c", "adk web --host 0.0.0.0 --port ${PORT:-8080} --no_use_local_storage ."]
