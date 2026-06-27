# ---------- Stage 1: Build React App ----------
ARG FRONTEND_IMAGE
ARG BACKEND_IMAGE

FROM ${FRONTEND_IMAGE} AS frontend-build

# following args should be inside the frontend-build stage, else they will be picked
ARG FRONTEND_ENV
ARG BACKEND_URL
ARG PREVIEW_DOMAIN=emergentagent.com
# GCP Artifact Registry build args (optional)
ARG ARTIFACT_REGISTRY_AUTH_TOKEN
ARG ARTIFACT_REGISTRY_NPM_REGISTRY
ARG RETRY_MAX_ATTEMPTS
ARG RETRY_BASE_DELAY

ENV FRONTEND_ENV=REACT_APP_BACKEND_URL=${BACKEND_URL}

WORKDIR /app
RUN echo "[BUILD_LOG] Copying frontend files..."
RUN echo "[BUILD_LOG] BACKEND_URL=${BACKEND_URL}"
RUN echo "[BUILD_LOG] PREVIEW_DOMAIN=${PREVIEW_DOMAIN}"
COPY frontend/ /app/

RUN echo "[BUILD_LOG] Setting up frontend environment..."
# Escape dots in PREVIEW_DOMAIN for sed regex
RUN ESCAPED_DOMAIN=$(echo "${PREVIEW_DOMAIN}" | sed 's/\./\\./g') && \
    sed -i "s|https://[^/]*preview[^/]*\.${ESCAPED_DOMAIN}[a-z]*|${BACKEND_URL}|g" /app/.env || true
RUN cat /app/.env || true

# AG-356: normalize the PostHog snippet baked into farm/shadcn/mono frontends
# by the agent template (app-builder PR #178, Jan 2026). Substitutions are
# range-scoped to the specific init() block containing the deprecated key, so
# any customer-installed PostHog snippets in the same file are left untouched.
# Idempotent: files without the deprecated key never have the range open.
RUN <<'EOF'
echo "[BUILD_LOG] AG-356: normalizing PostHog config in index.html..."
find /app -maxdepth 3 -type f -name 'index.html' | while read -r f; do
  grep -q 'phc_xAvL2Iq4tFmANRE7kzbKwaSqp1HJjN7x48s3vr0CMjs' "$f" || continue
  echo "[BUILD_LOG]   patching $f"
  sed -i '/phc_xAvL2Iq4tFmANRE7kzbKwaSqp1HJjN7x48s3vr0CMjs/,/^[[:space:]]*})/{
    s|phc_xAvL2Iq4tFmANRE7kzbKwaSqp1HJjN7x48s3vr0CMjs|phc_yJW1VjHGGwmCbbrtczfqqNxgBDbhlhOWcdzcIJEOTFE|g
    s|https://us\.i\.posthog\.com|https://ap.emergent.sh|g
    s|https://app\.posthog\.com|https://ap.emergent.sh|g
  }' "$f"
done
true
EOF

# Configure npm registry (Artifact Registry) - using heredoc to hide auth token from logs
RUN <<EOF
if [ -n "$ARTIFACT_REGISTRY_NPM_REGISTRY" ] && [ -n "$ARTIFACT_REGISTRY_AUTH_TOKEN" ]; then
    echo "[BUILD_LOG] Configuring Artifact Registry npm registry..."
    REGISTRY_HOST=$(echo "$ARTIFACT_REGISTRY_NPM_REGISTRY" | sed 's|https://||' | sed 's|/$||')
    npm config set registry "$ARTIFACT_REGISTRY_NPM_REGISTRY"
    npm config set "//${REGISTRY_HOST}/:_authToken" "$ARTIFACT_REGISTRY_AUTH_TOKEN"
    echo "always-auth=true" >> ~/.npmrc
fi
EOF

RUN echo "[BUILD_LOG] Installing and building frontend dependencies..."
RUN retry_with_backoff() { \
      local max_attempts=${RETRY_MAX_ATTEMPTS}; \
      local base_delay=${RETRY_BASE_DELAY}; \
      local attempt=1; \
      while [ $attempt -le $max_attempts ]; do \
        echo "[RETRY] Attempt $attempt of $max_attempts: $*"; \
        if "$@"; then return 0; fi; \
        if [ $attempt -lt $max_attempts ]; then \
          local delay=$base_delay; \
          local j=1; \
          while [ $j -lt $attempt ]; do delay=$((delay * 2)); j=$((j + 1)); done; \
          echo "[RETRY] Command failed, retrying in ${delay}s..."; \
          sleep $delay; \
        fi; \
        attempt=$((attempt + 1)); \
      done; \
      echo "[RETRY] All $max_attempts attempts failed"; \
      return 1; \
    }; \
    retry_with_backoff yarn install --check-files --network-timeout 100000 && yarn build

# Handle both 'build' and 'dist' output directories (CRA vs Vite)
RUN if [ -d "dist" ] && [ ! -d "build" ]; then \
        echo "[BUILD_LOG] Renaming dist to build"; \
        mv dist build; \
    fi

# ---------- Final Image ----------
FROM ${BACKEND_IMAGE}

# Optional post-install commands
ARG POST_INSTALL_COMMANDS=""
# GCP Artifact Registry build args (optional)
ARG ARTIFACT_REGISTRY_AUTH_TOKEN
ARG ARTIFACT_REGISTRY_PYPI_INDEX
ARG RETRY_MAX_ATTEMPTS
ARG RETRY_BASE_DELAY

RUN echo "[BUILD_LOG] Setting up backend environment..."
RUN echo "[BUILD_LOG] Copying backend files..."
COPY . /app

# Copy entrypoint script
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# Install Nginx and other dependencies
ENV DEBIAN_FRONTEND=noninteractive

# Copy nginx config after installation
COPY nginx.conf /etc/nginx/nginx.conf

# Copy built frontend AFTER Nginx is installed
# This works with both 'build' (CRA) and 'dist' (Vite) via symlink
COPY --from=frontend-build /app/build /usr/share/nginx/html

# Install Python dependencies for backend
RUN echo "[BUILD_LOG] Installing Python dependencies..."
# Emergent Integrations is a private package that is hosted on a cloudfront CDN
ARG EMERGENT_PYPI_INDEX=https://d33sy5i8bnduwe.cloudfront.net/simple/
RUN pip config set global.extra-index-url "${EMERGENT_PYPI_INDEX}"
# Configure Artifact Registry PyPI if provided - using heredoc to hide auth token from logs
RUN <<EOF
if [ -n "$ARTIFACT_REGISTRY_PYPI_INDEX" ] && [ -n "$ARTIFACT_REGISTRY_AUTH_TOKEN" ]; then
    echo "[BUILD_LOG] Configuring Artifact Registry PyPI index..."
    pip config set global.index-url "https://oauth2accesstoken:${ARTIFACT_REGISTRY_AUTH_TOKEN}@$(echo $ARTIFACT_REGISTRY_PYPI_INDEX | sed 's|https://||')"
fi
EOF
# --no-dependencies to avoid conflicts, as we are installing pip freeze output, all the dependencies are already listed
RUN retry_with_backoff() { \
      local max_attempts=${RETRY_MAX_ATTEMPTS}; \
      local base_delay=${RETRY_BASE_DELAY}; \
      local attempt=1; \
      while [ $attempt -le $max_attempts ]; do \
        echo "[RETRY] Attempt $attempt of $max_attempts: $*"; \
        if "$@"; then return 0; fi; \
        if [ $attempt -lt $max_attempts ]; then \
          local delay=$base_delay; \
          local j=1; \
          while [ $j -lt $attempt ]; do delay=$((delay * 2)); j=$((j + 1)); done; \
          echo "[RETRY] Command failed, retrying in ${delay}s..."; \
          sleep $delay; \
        fi; \
        attempt=$((attempt + 1)); \
      done; \
      echo "[RETRY] All $max_attempts attempts failed"; \
      return 1; \
    }; \
    if grep -qi "^litellm" /app/backend/requirements.txt 2>/dev/null; then \
        echo "[BUILD_LOG] Installing litellm from internal asset store..."; \
        pip install --no-cache-dir --no-dependencies "https://customer-assets.emergentagent.com/internal-asset/library/litellm-1.80.0-py3-none-any.whl"; \
        sed -i '/^litellm/Id' /app/backend/requirements.txt; \
    fi; \
    retry_with_backoff pip install --no-cache-dir --no-dependencies -r /app/backend/requirements.txt

# Run optional post-install commands if provided
RUN if [ -n "$POST_INSTALL_COMMANDS" ]; then \
        echo "[BUILD_LOG] Running post-install commands: $POST_INSTALL_COMMANDS"; \
        eval "$POST_INSTALL_COMMANDS"; \
    fi

# Add env variables if needed
ENV PYTHONUNBUFFERED=1

# Start both services: Uvicorn and Nginx
CMD ["bash", "/entrypoint.sh"]