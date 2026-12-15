# LeakGuard (SYNTHETIC data only). Pinned to Python 3.11.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY pyproject.toml Makefile ./
COPY src ./src
COPY evals ./evals
COPY config ./config
COPY tests ./tests
COPY data/sample ./data/sample
COPY docker/entrypoint.sh ./docker/entrypoint.sh

# run as a non-root user; data/ holds generated data and agent state (a volume in compose)
RUN chmod +x docker/entrypoint.sh && useradd --create-home --uid 10001 app && mkdir -p data && chown -R app:app /app
USER app

EXPOSE 8000 8501
ENTRYPOINT ["docker/entrypoint.sh"]
CMD ["api"]
