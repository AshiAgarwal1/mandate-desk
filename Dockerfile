FROM python:3.12.7-slim
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd -m app && chown -R app /app
USER app
EXPOSE 8000
# headless run first (prints the headline numbers + writes out/), then serve the dashboard
CMD ["sh", "-c", "python -m pms.cli && uvicorn pms.api:app --host 0.0.0.0 --port 8000"]
