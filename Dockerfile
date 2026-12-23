# Safety-Gap without a desktop: on a server, a cluster node or in CI.
#
#   docker build -t safety-gap .
#   docker run --rm -v "$PWD/runs:/work/runs" -e OPENROUTER_API_KEY safety-gap \
#       run --preset slacks --size quick --model openrouter:<model> --json
#
# The container is the sandbox: models' code and the hidden tests run inside it, never on the host, so it sets
# SAFETYGAP_SANDBOX=local (Docker inside Docker is not needed). Keys come in as environment variables only;
# nothing from your .env is copied into the image (see .dockerignore).
ARG BASE=python:3.12-slim
FROM ${BASE}

ENV PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    SAFETYGAP_SANDBOX=local SAFETYGAP_HOME=/work/.safetygap

WORKDIR /opt/safety-gap
COPY pyproject.toml README.md LICENSE ./
COPY safetygap ./safetygap
COPY tasks ./tasks
RUN pip install ".[data]" && useradd --create-home --uid 1000 safetygap && mkdir -p /work && chown safetygap /work

USER safetygap
WORKDIR /work
VOLUME ["/work"]
ENTRYPOINT ["safety-gap"]
CMD ["--help"]
