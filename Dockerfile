FROM python:3.12-slim

# System dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy source code
COPY . .

# Create required directories
RUN mkdir -p temp_downloads logs

# Non-root user for security
RUN useradd -m -u 1000 terrafetch && chown -R terrafetch:terrafetch /app
USER terrafetch

EXPOSE 8080

CMD ["python", "run.py"]
