FROM node:25-alpine AS frontend-build

WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
COPY job-source-resource-profiles.json /job-source-resource-profiles.json
ARG VITE_FIREBASE_API_KEY
ARG VITE_FIREBASE_APP_ID
ARG VITE_FIREBASE_PROJECT_ID
ARG VITE_RECAPTCHA_ENTERPRISE_SITE_KEY
ENV VITE_FIREBASE_API_KEY=${VITE_FIREBASE_API_KEY}
ENV VITE_FIREBASE_APP_ID=${VITE_FIREBASE_APP_ID}
ENV VITE_FIREBASE_PROJECT_ID=${VITE_FIREBASE_PROJECT_ID}
ENV VITE_RECAPTCHA_ENTERPRISE_SITE_KEY=${VITE_RECAPTCHA_ENTERPRISE_SITE_KEY}
RUN npm run build

FROM python:3.15-alpine AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_ENV=production
WORKDIR /app
COPY pyproject.toml README.md ./
COPY job_board_mcp ./job_board_mcp
# Upgrade OS libraries even when the upstream Python image has not been rebuilt.
# Alpine omits the Debian login/mount/systemd/Perl packages flagged in the scan.
RUN apk upgrade --no-cache \
    && python -m pip install --no-cache-dir --upgrade pip \
    && python -m pip install --no-cache-dir . \
    && python -m pip uninstall --yes pip setuptools wheel \
    && adduser -D -u 10001 appuser
COPY --from=frontend-build --chown=10001:10001 /web/dist /app/frontend/dist
USER 10001:10001
EXPOSE 8080
CMD ["uvicorn", "job_board_mcp.web:app", "--host", "0.0.0.0", "--port", "8080"]
