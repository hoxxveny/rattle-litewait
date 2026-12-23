FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN useradd --create-home --uid 1001 studio
WORKDIR /app
COPY pyproject.toml ./
COPY studio ./studio
RUN pip install --no-cache-dir .
USER studio
EXPOSE 8000
# The API never runs user code; workers do, on separate KVM hosts (deploy/worker).
CMD ["uvicorn", "studio.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--workers", "2"]
