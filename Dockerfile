FROM docker.m.daocloud.io/library/python:3.12-slim

WORKDIR /app

COPY pyproject.toml ./
COPY src/ src/

RUN pip install --no-cache-dir -e .

CMD ["python", "-m", "fare_radar"]
