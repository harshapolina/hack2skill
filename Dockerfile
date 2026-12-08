FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
RUN useradd --create-home reliefnet
COPY requirements.txt requirements-offline.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=reliefnet:reliefnet agents agents
COPY --chown=reliefnet:reliefnet api api
COPY --chown=reliefnet:reliefnet core core
COPY --chown=reliefnet:reliefnet services services
COPY --chown=reliefnet:reliefnet web web
COPY --chown=reliefnet:reliefnet data data
USER reliefnet
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn api.main:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips=\"*\" --no-access-log"]
