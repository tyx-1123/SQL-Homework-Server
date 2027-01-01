ARG BASE_REGISTRY=
FROM ${BASE_REGISTRY}python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 tzdata && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -u 10001 -m sqlhw
COPY app app
COPY executor/real_backend.py executor/real_backend.py
RUN mkdir uploads exports && chown sqlhw:sqlhw uploads exports
ENV TZ=Asia/Shanghai PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER sqlhw
