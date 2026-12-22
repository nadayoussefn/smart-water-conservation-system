FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 5000
# 2 workers x 4 threads is plenty for a few ESP32 boards and the app.
# Hosting services choose the port with PORT. --preload creates the tables once, before the workers start.
CMD ["sh", "-c", "exec gunicorn --preload --bind 0.0.0.0:${PORT:-5000} --workers ${WEB_CONCURRENCY:-2} --threads 4 --timeout 30 wsgi:app"]
