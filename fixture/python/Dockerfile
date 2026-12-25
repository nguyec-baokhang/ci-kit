FROM python:3.14-slim

WORKDIR /app
COPY pyproject.toml ./
COPY src ./src

RUN useradd --uid 65532 --create-home --shell /usr/sbin/nologin appuser \
    && chown -R appuser:appuser /app

USER 65532:65532

ENTRYPOINT ["python3", "-c", "import sys; sys.path.insert(0, '/app/src'); from fixture_pkg import greet; print(greet('container'))"]
