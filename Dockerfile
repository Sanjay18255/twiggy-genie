FROM python:3.13-slim
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY data/raw/twiggy_genie_v1/restaurants.json data/raw/twiggy_genie_v1/dishes.json data/raw/twiggy_genie_v1/intents.json data/raw/twiggy_genie_v1/README.md ./data/raw/twiggy_genie_v1/
EXPOSE 8080
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips='*'"]
