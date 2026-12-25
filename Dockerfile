# Use Python 3.12 slim image
FROM python:3.12-slim

# Set working directory
WORKDIR /app

# Clean logs, no .pyc files in the image layer
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Copy requirements and install Python dependencies
COPY chore_tracker/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Copy the application code
COPY chore_tracker/ ./chore_tracker/
COPY wsgi.py ./

# Run as an unprivileged user (uid 1000 by default, same as the deploy user on a
# typical Linux host). docker-compose overrides this with CONTAINER_UID/GID so
# the files the app creates in chore_data/ stay owned by the host user.
RUN useradd --create-home --uid 1000 appuser \
    && mkdir -p /app/data \
    && chown -R appuser:appuser /app
USER appuser

# Expose port
EXPOSE 5000

# Set environment variables
ENV FLASK_APP=chore_tracker.app
ENV FLASK_RUN_HOST=0.0.0.0
ENV FLASK_RUN_PORT=5000
ENV PYTHONPATH=/app

# Health check — python is guaranteed present in the image, curl is not
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/healthz')" || exit 1

# Start command — gunicorn.
# * one worker, four threads: Flask-Limiter's counters are per process, so a
#   single worker makes the configured rate limits exact, and SQLite gets a
#   single writer instead of two competing ones (#12).
# * --preload runs init_db() once in the master process.
# * --no-control-socket: the control socket lives under $HOME; we do not use it.
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "1", "--threads", "4", "--preload", "--no-control-socket", "--access-logfile", "-", "--error-logfile", "-", "wsgi:app"]
