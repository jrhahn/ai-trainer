# syntax=docker/dockerfile:1.7

# Every image by tag and digest (ai-trainer-ops#360): a tag can be moved under
# the same name, a digest cannot. Dependabot's docker entry moves both, and it
# reads FROM lines only, which is why uv comes in as a stage of its own.
FROM ghcr.io/astral-sh/uv:0.13.15@sha256:9e1afff0fa28872489c48436636abdb8b81f1a7cb4ad2052e73cb28b834f0027 AS uv

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

COPY --from=uv /uv /uvx /bin/

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY . .

RUN chmod +x entrypoint.sh

# Drop root (#682). The process needs no write access to the image: logging.yaml
# uses StreamHandlers only, PYTHONDONTWRITEBYTECODE is set, and Alembic writes
# to the database rather than to disk.
#
# The one writable path is the bind-mounted Authelia user store
# (./authelia:/authelia-config), whose ownership comes from the *host*, not from
# here — so APP_UID must match the owner of that directory on the deploy host,
# or registration starts failing. 1000 is the first non-root user on a stock
# Debian/Ubuntu host, which is what the Ansible deploy runs as. The backend
# checks this at startup and logs a warning if it cannot write there
# (``warn_if_authelia_user_store_unwritable``), so a mismatch is visible in the
# logs rather than only in a failed sign-up.
ARG APP_UID=1000
ARG APP_GID=1000
RUN groupadd --gid "${APP_GID}" app \
    && useradd --uid "${APP_UID}" --gid "${APP_GID}" --no-create-home --shell /usr/sbin/nologin app \
    && chown -R "${APP_UID}:${APP_GID}" /app

USER app

EXPOSE 8000

CMD ["./entrypoint.sh"]