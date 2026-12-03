# SPDX-License-Identifier: EUPL-1.2
# ToleranceArena from the locked environment (uv.lock). Builds with podman and with docker:
#
#   podman build -t tolerance-arena -f Containerfile .
#   podman run --rm tolerance-arena                     # arena doctor
#   podman run --rm tolerance-arena sweep --angles-deg 0,30,45,60,90 --offsets-mm=-1.2
#   podman run --rm -v "$PWD:/work" tolerance-arena search --spec mechanism.yaml --output bundle
#
# The image runs as an unprivileged user (uid 10001) and keeps no key and no network need.
# Base image: python:3.12-slim-bookworm, glibc 2.36, linux/amd64. Digest seen on 2026-12-03:
#   sha256:1475c4f5b6bcb7d35e57661d6f5d7429ec4041275633c15f2b49350ac898276d
# The tag moves with Debian security updates; to rebuild the same base, pin that digest.
FROM docker.io/library/python:3.12-slim-bookworm AS build

# The environment sits at /opt/arena in both stages, so the interpreter links in it stay valid.
ENV UV_PROJECT_ENVIRONMENT=/opt/arena \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN pip install --no-cache-dir uv==0.13.12

WORKDIR /src
# Dependencies first, so a change to the source does not download them again.
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --locked --no-dev --no-install-project --no-editable
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

FROM docker.io/library/python:3.12-slim-bookworm

LABEL org.opencontainers.image.title="ToleranceArena" \
      org.opencontainers.image.description="Clearance verifier for a moving mechanism" \
      org.opencontainers.image.source="https://github.com/vladimirrott/tolerance-arena" \
      org.opencontainers.image.licenses="EUPL-1.2"

# The wheel of the CAD kernel links libGL, libX11 and libexpat, which the slim image lacks.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libx11-6 libexpat1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 --shell /usr/sbin/nologin arena
COPY --from=build /opt/arena /opt/arena
ENV PATH="/opt/arena/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1

USER arena
WORKDIR /work
ENTRYPOINT ["arena"]
CMD ["doctor"]
