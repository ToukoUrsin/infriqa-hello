FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# the catalogue is rebuilt from the committed sources on every image build (deterministic, no LLM at this step)
COPY pipeline pipeline
COPY data/raw data/raw
COPY data/build/ja_structured.jsonl data/build/
RUN gunzip -k data/raw/indian_medicine_data.csv.gz \
 && python -I pipeline/build_catalog.py data/raw/janaushadhi_products_2026-12-03.csv data/build/ja_structured.jsonl data/raw/indian_medicine_data.csv data/catalog.sqlite \
 && rm data/raw/indian_medicine_data.csv
COPY app app
COPY numbers.json ./
ARG APP_VERSION=v3.1
ENV APP_VERSION=$APP_VERSION PORT=8080 PYTHONUNBUFFERED=1
EXPOSE 8080
RUN useradd -r -u 10001 app && chown -R app /srv
USER app
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips='*' --no-server-header"]
