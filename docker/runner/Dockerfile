# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Install runtime dependencies and language toolchains (Python, JS/TS, PHP, Git)
RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    nodejs \
    npm \
    php-cli \
    phpunit \
    composer \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install Python analysis tools
RUN pip install --no-cache-dir \
    ruff \
    pytest \
    radon \
    pip-audit

# Install JavaScript analysis tools globally
RUN npm install -g --no-fund --no-audit eslint

# Create non-root runner user with UID 1000 (D-002)
RUN groupadd -g 1000 runner && \
    useradd -u 1000 -g runner -m -s /bin/bash runner

# Setup isolated workspace directory
RUN mkdir -p /workspace /tmp/runner && \
    chown -R runner:runner /workspace /tmp/runner

WORKDIR /workspace
USER runner

CMD ["/bin/bash"]
