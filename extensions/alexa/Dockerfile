FROM python:3.14-slim

RUN groupadd -r alexa && useradd -r -g alexa -d /app alexa

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ src/

RUN chown -R alexa:alexa /app
USER alexa

EXPOSE 8443

CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8443", "--log-level", "info"]
