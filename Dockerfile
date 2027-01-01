FROM python:3.13-slim
LABEL org.opencontainers.image.source="https://github.com/RatneshwarPandey12220865/driftguard"
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir ".[server]"
RUN useradd --create-home app && mkdir /data && chown app /data
USER app
VOLUME /data
EXPOSE 8080
CMD ["driftguard", "serve", "--db", "/data/contracts.db", "--host", "0.0.0.0"]
