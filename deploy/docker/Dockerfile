# Stage 1: Build Flutter Web bundle
ARG FLUTTER_IMAGE=ghcr.io/cirruslabs/flutter:stable
FROM ${FLUTTER_IMAGE} AS flutter-builder
WORKDIR /src/apps/zero_data
COPY apps/zero_data/pubspec.yaml apps/zero_data/pubspec.lock ./
RUN flutter pub get --offline || flutter pub get
COPY apps/zero_data ./
RUN flutter build web --release --no-web-resources-cdn

# Stage 2: Minimal Python runtime serving API + compiled Web UI
FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src src
RUN pip install --no-cache-dir .
COPY --from=flutter-builder /src/apps/zero_data/build/web /app/web
RUN mkdir -p /data && chown 10001:10001 /data
USER 10001:10001
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app/src POLARS_MAX_THREADS=1 OPENBLAS_NUM_THREADS=1 ZDG_DATA_DIR=/data ZDG_HOST=0.0.0.0 ZDG_WEB_DIR=/app/web
EXPOSE 8000
CMD ["python", "-m", "zero_data.server"]
