FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir ".[all]" \
    && useradd --system --uid 10001 agent
USER agent
EXPOSE 8080
CMD ["incident-agent"]
