FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

WORKDIR /opt/manager

COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY manager.py ./

# The manager is the only service that may create sandboxes. It reaches the
# runtime through the mounted socket, so it needs the docker group; it is given
# no other host privilege and never listens publicly.
RUN groupadd --system manager --gid 2000 \
    && useradd --uid 2000 --gid 2000 --no-create-home --shell /usr/sbin/nologin manager \
    && chown -R manager:manager /opt/manager

USER 2000:2000

EXPOSE 9000

CMD ["uvicorn", "manager:app", "--host", "0.0.0.0", "--port", "9000", "--no-access-log", "--no-server-header", "--log-level", "warning"]
