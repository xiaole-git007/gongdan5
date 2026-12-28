FROM nginx:1.27-alpine AS frontend
COPY frontend /usr/share/nginx/html
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf

FROM python:3.11-slim AS api
WORKDIR /app
COPY deploy/api.txt .
RUN pip install --no-cache-dir -r api.txt
COPY backend backend
COPY database database
COPY samples samples
COPY badcases badcases
COPY evaluation/results/summary.json evaluation/results/summary.json
COPY checks/results/summary.json checks/results/summary.json
RUN mkdir -p frontend runtime
CMD ["uvicorn","backend.app:app","--host","0.0.0.0","--port","8000"]

FROM pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime AS model
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir fastapi==0.115.12 uvicorn==0.34.2 httpx==0.28.1 numpy==1.26.4 scipy==1.13.1 onnxruntime==1.19.2 opencv-python==4.11.0.86 ultralytics==8.4.121
COPY services services

