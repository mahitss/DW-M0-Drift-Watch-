FROM python:3.12.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
WORKDIR /app
COPY requirements.lock ./
RUN python -m pip install --no-cache-dir --require-hashes -r requirements.lock
COPY pyproject.toml README.md ./
COPY src/ src/
COPY backend/ backend/
COPY dashboard/ dashboard/
COPY .streamlit/config.toml .streamlit/config.toml
COPY configs/ configs/
RUN python -m pip install --no-cache-dir --no-build-isolation --no-deps . \
    && python -m pip check \
    && useradd --create-home --uid 1000 driftwatch \
    && mkdir -p data/raw artifacts docs \
    && chown -R driftwatch:driftwatch data artifacts docs
USER driftwatch
EXPOSE 8000 8501
CMD ["uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-proxy-headers"]
