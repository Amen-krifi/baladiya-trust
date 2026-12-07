# Telemetry gRPC server + field simulator (Person D).
# Small image: only the gRPC packages, not the whole Django stack.
#   docker compose up -d grpc-telemetry
#   docker compose run --rm simulator --realistic 10 --delay 3
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY grpc_service/requirements.txt /app/grpc_service/requirements.txt
RUN pip install --upgrade pip && pip install -r /app/grpc_service/requirements.txt

COPY protos /app/protos
COPY grpc_service /app/grpc_service
COPY simulator /app/simulator

RUN adduser --disabled-password --gecos "" appuser
USER appuser

ENV GRPC_BIND_HOST=0.0.0.0 \
    GRPC_SERVER_PORT=50051
EXPOSE 50051

CMD ["python", "-m", "grpc_service.server"]
