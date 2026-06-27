#!/bin/sh
set -e

# Retry function with exponential backoff
retry_with_backoff() {
  local max_attempts=${RETRY_MAX_ATTEMPTS:-3}
  local base_delay=${RETRY_BASE_DELAY:-5}
  local attempt=1
  while [ $attempt -le $max_attempts ]; do
    echo "[RETRY] Attempt $attempt of $max_attempts: $*"
    if "$@"; then
      return 0
    fi
    if [ $attempt -lt $max_attempts ]; then
      local delay=$base_delay
      local j=1
      while [ $j -lt $attempt ]; do delay=$((delay * 2)); j=$((j + 1)); done
      echo "[RETRY] Command failed, retrying in ${delay}s..."
      sleep $delay
    fi
    attempt=$((attempt + 1))
  done
  echo "[RETRY] All $max_attempts attempts failed"
  return 1
}

echo "[FRONTEND_BUILD] Starting frontend build and artifact publishing..."

# Use SOURCE_DIR if set (Kaniko override), otherwise default to /workspace/source (Cloud Build)
SOURCE_DIR="${SOURCE_DIR:-/workspace/source}"

# Check if frontend directory exists
if [ ! -d "${SOURCE_DIR}/frontend" ]; then
    echo "[FRONTEND_BUILD] No frontend directory found at ${SOURCE_DIR}/frontend, skipping build"
    exit 0
fi

cd "${SOURCE_DIR}/frontend"

# Update environment configuration
echo "[FRONTEND_BUILD] Configuring environment..."
if [ -f ".env" ]; then
    # Escape dots in PREVIEW_DOMAIN for sed regex (default to emergentagent.com if not set)
    PREVIEW_DOMAIN="${PREVIEW_DOMAIN:-emergentagent.com}"
    ESCAPED_DOMAIN=$(echo "${PREVIEW_DOMAIN}" | sed 's/\./\\./g')
    sed -i "s|https://[^/]*preview[^/]*\.${ESCAPED_DOMAIN}[a-z]*|${BACKEND_URL}|g" .env || true

    echo "Environment configuration:"
    cat .env
fi

# Configure npm registry (Artifact Registry) if provided
if [ -n "$ARTIFACT_REGISTRY_NPM_REGISTRY" ] && [ -n "$ARTIFACT_REGISTRY_AUTH_TOKEN" ]; then
    echo "[FRONTEND_BUILD] Configuring Artifact Registry npm registry: $ARTIFACT_REGISTRY_NPM_REGISTRY"
    REGISTRY_HOST=$(echo "$ARTIFACT_REGISTRY_NPM_REGISTRY" | sed 's|https://||' | sed 's|/$||')
    npm config set registry "$ARTIFACT_REGISTRY_NPM_REGISTRY"
    npm config set "//${REGISTRY_HOST}/:_authToken" "$ARTIFACT_REGISTRY_AUTH_TOKEN"
    echo "always-auth=true" >> ~/.npmrc
fi

# Install dependencies and build
echo "[FRONTEND_BUILD] Installing dependencies..."
retry_with_backoff yarn install --prefer-offline --check-files --network-timeout 100000

# AG-356: normalize the PostHog snippet baked into farm/shadcn/mono frontends
# by the agent template (app-builder PR #178, Jan 2026). Patch the un-minified
# source so yarn build copies the corrected snippet into the output. Range
# addressing limits substitutions to the bad init() block, leaving any
# customer-installed PostHog snippets untouched. Idempotent.
echo "[FRONTEND_BUILD] AG-356: normalizing PostHog config in source index.html..."
find . -maxdepth 3 -type f -name 'index.html' ! -path './node_modules/*' | while read -r f; do
    grep -q 'phc_xAvL2Iq4tFmANRE7kzbKwaSqp1HJjN7x48s3vr0CMjs' "$f" || continue
    echo "[FRONTEND_BUILD]   patching $f"
    sed -i '/phc_xAvL2Iq4tFmANRE7kzbKwaSqp1HJjN7x48s3vr0CMjs/,/^[[:space:]]*})/{
        s|phc_xAvL2Iq4tFmANRE7kzbKwaSqp1HJjN7x48s3vr0CMjs|phc_yJW1VjHGGwmCbbrtczfqqNxgBDbhlhOWcdzcIJEOTFE|g
        s|https://us\.i\.posthog\.com|https://ap.emergent.sh|g
        s|https://app\.posthog\.com|https://ap.emergent.sh|g
    }' "$f"
done

echo "[FRONTEND_BUILD] Building frontend..."
yarn build

# Validate required environment variables
if [ -z "$DEPLOYMENT_NAME" ]; then
    echo "[FRONTEND_BUILD] Error: DEPLOYMENT_NAME environment variable is required"
    exit 1
fi

if [ -z "$USER_ID" ]; then
    echo "[FRONTEND_BUILD] Error: USER_ID environment variable is required"
    exit 1
fi

# Validate required environment variables for R2 upload
if [ -z "$TAG" ]; then
    echo "[FRONTEND_BUILD] Error: TAG environment variable is required"
    exit 1
fi

if [ -z "$CLOUDFLARE_ACCOUNT_ID" ]; then
    echo "[FRONTEND_BUILD] Error: CLOUDFLARE_ACCOUNT_ID environment variable is required"
    exit 1
fi

if [ -z "$CLOUDFLARE_API_TOKEN" ]; then
    echo "[FRONTEND_BUILD] Error: CLOUDFLARE_API_TOKEN environment variable is required"
    exit 1
fi

if [ -z "$CLOUDFLARE_ARTIFACTS_BUCKET" ]; then
    echo "[FRONTEND_BUILD] Error: CLOUDFLARE_ARTIFACTS_BUCKET environment variable is required"
    exit 1
fi

# Configure s5cmd for R2 upload (s5cmd pre-installed in base image)
echo "[FRONTEND_BUILD] Configuring s5cmd for Cloudflare R2..."
export AWS_ACCESS_KEY_ID="${AWS_ACCESS_KEY_ID}"
export AWS_SECRET_ACCESS_KEY="${AWS_SECRET_ACCESS_KEY}"
R2_ENDPOINT="https://${CLOUDFLARE_ACCOUNT_ID}.r2.cloudflarestorage.com"

# Upload files to R2 artifacts bucket using s5cmd sync
echo "[FRONTEND_BUILD] Uploading files to R2: ${CLOUDFLARE_ARTIFACTS_BUCKET}/${DEPLOYMENT_NAME}/${TAG}/build/"
# Support both CRA (build) and Vite (dist) output directories
if [ -d "build" ]; then
    BUILD_DIR="build"
elif [ -d "dist" ]; then
    BUILD_DIR="dist"
else
    echo "[FRONTEND_BUILD] Error: Neither 'build' nor 'dist' directory found"
    exit 1
fi
echo "[FRONTEND_BUILD] Using build directory: ${BUILD_DIR}"
cd "${BUILD_DIR}"

echo "Syncing files to s3://${CLOUDFLARE_ARTIFACTS_BUCKET}/${DEPLOYMENT_NAME}/${TAG}/build/"
s5cmd --endpoint-url "${R2_ENDPOINT}" sync . "s3://${CLOUDFLARE_ARTIFACTS_BUCKET}/${DEPLOYMENT_NAME}/${TAG}/build/"

if [ $? -ne 0 ]; then
    echo "[FRONTEND_BUILD] Failed to sync files to R2"
    exit 1
fi

# Create and upload metadata
echo "[FRONTEND_BUILD] Creating and uploading metadata..."
cat > "/tmp/metadata.json" << EOF
{
  "deployment_name": "${DEPLOYMENT_NAME}",
  "tag": "${TAG}",
  "backend_url": "${BACKEND_URL}",
  "created_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "build_info": {
    "node_version": "$(node --version)",
    "yarn_version": "$(yarn --version)"
  }
}
EOF

# Upload metadata using s5cmd
s5cmd --endpoint-url "${R2_ENDPOINT}" cp "/tmp/metadata.json" "s3://${CLOUDFLARE_ARTIFACTS_BUCKET}/${DEPLOYMENT_NAME}/${TAG}/metadata.json"

if [ $? -ne 0 ]; then
    echo "[FRONTEND_BUILD] Failed to upload metadata"
    exit 1
fi

echo "[FRONTEND_BUILD] Build completed successfully!"
echo "[FRONTEND_BUILD] Files uploaded to: ${CLOUDFLARE_ARTIFACTS_BUCKET}/${DEPLOYMENT_NAME}/${TAG}/build/"
echo "[FRONTEND_BUILD] Metadata uploaded to: ${CLOUDFLARE_ARTIFACTS_BUCKET}/${DEPLOYMENT_NAME}/${TAG}/metadata.json"