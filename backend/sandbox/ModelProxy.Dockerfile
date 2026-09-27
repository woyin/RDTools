FROM python:3.14.7-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN groupadd --gid 1000 coder \
    && useradd --uid 1000 --gid coder --create-home --shell /usr/sbin/nologin coder \
    && mkdir -p /opt/model-proxy \
    && chown coder:coder /opt/model-proxy

COPY --chown=1000:1000 app/code_agent/model_proxy.py /opt/model-proxy/model_proxy.py
WORKDIR /opt/model-proxy
USER 1000:1000
ENTRYPOINT ["python3", "/opt/model-proxy/model_proxy.py"]
