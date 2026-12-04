FROM python:3.11-slim

# System deps required by Playwright's headless Chromium
# (python:3.11-slim strips these out)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libnss3 libnspr4 libdbus-1-3 \
    libatk1.0-0 libatk-bridge2.0-0 libcups2 \
    libdrm2 libxkbcommon0 libxcomposite1 libxdamage1 \
    libxfixes3 libxrandr2 libgbm1 libasound2 \
    libx11-6 libxext6 libxcb1 libx11-xcb1 \
    wget fonts-liberation ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install uv for fast dependency resolution
RUN pip install uv

COPY pyproject.toml .

# Install all AI extras (includes playwright, lxml, beautifulsoup4, etc.)
RUN uv pip install --system --no-cache ".[ai]"

# Download Playwright's Chromium browser binary (~150 MB)
RUN playwright install chromium

COPY . .

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]
