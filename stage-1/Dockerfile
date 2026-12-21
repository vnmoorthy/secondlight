FROM python:3.12-slim
WORKDIR /app
COPY app/ /app/
RUN mkdir -p /data
ENV DATA_DIR=/data PYTHONUNBUFFERED=1
CMD ["python3", "/app/server.py"]
