FROM python:3.12-slim
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONDONTWRITEBYTECODE=1
RUN pip install --no-cache-dir "pytest>=8,<10"
WORKDIR /workspace
USER 65534:65534
ENTRYPOINT ["python", "-m", "pytest"]
