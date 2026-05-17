FROM python:3.14-slim

RUN groupadd -r ghome && useradd -r -g ghome -d /app ghome

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ src/

RUN chown -R ghome:ghome /app
USER ghome

EXPOSE 8444

CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8444", "--log-level", "info"]
