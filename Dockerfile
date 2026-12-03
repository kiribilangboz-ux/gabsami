FROM python:3.11-slim

ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONUNBUFFERED=1

WORKDIR /app

# Install curl, ca-certificates, tar, and nginx (WebSocket reverse proxy + healthcheck)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    tar \
    nginx \
    && rm -rf /var/lib/apt/lists/*

# Install official Linux amd64 sing-box binary (v1.14.2)
ARG SINGBOX_VERSION=1.14.2
RUN curl -fsSL "https://github.com/SagerNet/sing-box/releases/download/v${SINGBOX_VERSION}/sing-box-${SINGBOX_VERSION}-linux-amd64.tar.gz" -o sing-box.tar.gz \
    && tar -xzf sing-box.tar.gz \
    && mv sing-box-${SINGBOX_VERSION}-linux-amd64/sing-box /usr/local/bin/sing-box \
    && chmod +x /usr/local/bin/sing-box \
    && rm -rf sing-box.tar.gz sing-box-${SINGBOX_VERSION}-linux-amd64

COPY entrypoint.py .

ENV PORT=8080
ENV WS_PATH=/ws
EXPOSE 8080

CMD ["python", "entrypoint.py"]
