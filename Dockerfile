FROM python:3.11.12-slim-bookworm AS dependencies
WORKDIR /build
COPY . .
RUN python -m venv /opt/venv \
    && if [ -d .wheelhouse ]; then \
         /opt/venv/bin/python -m pip install --no-cache-dir --no-index --find-links .wheelhouse -r requirements-api.txt; \
       else \
         /opt/venv/bin/python -m pip install --no-cache-dir -r requirements-api.txt; \
       fi

FROM python:3.11.12-slim-bookworm

ARG GIT_COMMIT=unknown
LABEL org.opencontainers.image.revision=$GIT_COMMIT

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH \
    ROUTER_RUNTIME=/app/runtime \
    OMP_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=1

WORKDIR /app
COPY --from=dependencies /opt/venv /opt/venv
COPY app/ app/
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.main:prilozhenie", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
