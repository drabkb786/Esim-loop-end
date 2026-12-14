FROM python:3.12-slim-bookworm AS wheels
WORKDIR /build
COPY requirements.txt pyproject.toml README.md LICENSE THIRD_PARTY_NOTICES.md ./
COPY src ./src
RUN python -m pip wheel --require-hashes --only-binary=:all: --no-cache-dir --wheel-dir /wheels -r requirements.txt \
    && python -m pip wheel --no-deps --no-cache-dir --wheel-dir /wheels .

FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/state
RUN --mount=type=bind,from=wheels,source=/wheels,target=/wheels \
    python -m pip install --no-cache-dir --no-index --find-links=/wheels 'esim-loop-end[all]' \
    && python -m pip check \
    && groupadd --gid 10001 loopend \
    && useradd --uid 10001 --gid 10001 --home-dir /state --shell /usr/sbin/nologin loopend \
    && install -d -o 10001 -g 10001 -m 0700 /state
COPY --chown=10001:10001 examples/local.toml /state/config.toml
USER 10001:10001
WORKDIR /state
ENTRYPOINT ["esim-loop-end"]
CMD ["run", "/state/config.toml"]
