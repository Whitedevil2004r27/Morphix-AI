# Isolated Headless Browser Verifier for Morphix AI Full-Stack HTTPS CI
# Pinned to immutable node:24-bookworm-slim digest + exact playwright-core@1.66.1 lockfile.
# Installs Chromium ONLY (with libnss3-tools certutil) and runs strictly as non-root `pwuser` (UID 1001).

FROM node:24-bookworm-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202

ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

RUN set -eux; \
    groupadd -g 1001 pwuser; \
    useradd -m -u 1001 -g 1001 -s /bin/bash pwuser; \
    mkdir -p /opt/browser-verify /ms-playwright; \
    chown -R pwuser:pwuser /opt/browser-verify /ms-playwright

WORKDIR /opt/browser-verify
COPY --chown=pwuser:pwuser package.json package-lock.json ./

RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends libnss3-tools; \
    npm ci --omit=dev --no-audit --no-fund; \
    ./node_modules/.bin/playwright-core install --with-deps chromium; \
    chown -R pwuser:pwuser /opt/browser-verify /ms-playwright; \
    rm -rf /var/lib/apt/lists/* /root/.npm

COPY --chown=pwuser:pwuser studio_browser_verify.mjs ./

USER pwuser
ENTRYPOINT ["node", "/opt/browser-verify/studio_browser_verify.mjs"]
