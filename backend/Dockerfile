FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install python requirements
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy backend code
COPY . .

ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app

EXPOSE 8000
EXPOSE 8005

# If seeding stops (for example the embedding quota is exhausted) the API still starts; fix and run seed.py again.
CMD ["sh", "-c", "python seed.py || echo 'WARNING: seeding did not finish, see the error above. Starting the API anyway.'; uvicorn app.main:app --host 0.0.0.0 --port 8000"]
