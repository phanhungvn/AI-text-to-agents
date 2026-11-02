FROM agentstudio-backend:1.0.0

USER root
COPY tests/requirements.txt /tmp/test-requirements.txt
RUN pip install --no-cache-dir -r /tmp/test-requirements.txt && rm /tmp/test-requirements.txt

# The harness reads the per-session 0700 workspace trees from a read-only host mount,
# which needs root; it gets no docker socket and no writable path outside /tmp.
USER 0:0
WORKDIR /srv/tests
