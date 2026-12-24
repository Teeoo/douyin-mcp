FROM docker.1ms.run/library/python:3.12-slim-bookworm

ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
ARG APT_MIRROR=https://mirrors.tuna.tsinghua.edu.cn
ARG TZ=Asia/Shanghai

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app/src \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_INDEX_URL=${PIP_INDEX_URL} \
    TZ=${TZ} \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    DOUYIN_MCP_HOME=/data \
    DOUYIN_HEADLESS=1 \
    DOUYIN_CONTAINER=1 \
    MCP_TRANSPORT=streamable-http \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8000

WORKDIR /app
# The bundled Playwright Node driver needs libatomic before --with-deps can run.
RUN sed -i "s|http://deb.debian.org|${APT_MIRROR}|g; s|https://deb.debian.org|${APT_MIRROR}|g; s|http://security.debian.org|${APT_MIRROR}|g; s|https://security.debian.org|${APT_MIRROR}|g" /etc/apt/sources.list.d/debian.sources \
    && apt-get update -o APT::Update::Error-Mode=any \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends libatomic1 tzdata \
    && ln -snf /usr/share/zoneinfo/${TZ} /etc/localtime \
    && echo ${TZ} > /etc/timezone \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
# Keep runtime packages explicit here, including the HTTP client and V8-backed signer runtime.
RUN python -m pip install "fastmcp>=2.3,<3" "httpx>=0.27,<1" "playwright>=1.50,<2" "playwright-stealth>=2.0,<3" "py-mini-racer>=0.6,<1"
RUN python -c "import fastmcp, httpx, playwright, playwright_stealth, py_mini_racer; print('Docker runtime dependencies imported successfully')"
RUN python -m playwright install --with-deps chromium \
    && mkdir -p /data \
    && rm -rf /var/lib/apt/lists/*

COPY src ./src
RUN pip install --no-deps .

EXPOSE 8000
VOLUME ["/data"]
CMD ["douyin-mcp"]
