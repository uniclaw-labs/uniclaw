FROM python:3.14-slim

RUN groupadd -r router && useradd -r -g router -d /app -m router

WORKDIR /app

COPY extensions/command_router/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY extensions/command_router/src/ src/
COPY extensions/command_router/entrypoint.py .

# Copy uniclaw module for secret decryption
COPY src/uniclaw/ src/uniclaw/

RUN chown -R router:router /app

USER router

EXPOSE 8200

ENTRYPOINT ["python", "entrypoint.py"]
CMD []
