# The StratAI API for Cloud Run (docs/DEPLOYMENT.md section 7). Every native library comes inside a Python wheel, so no
# system package is installed. The web app is not in this image: Firebase Hosting serves it.
FROM python:3.11.9-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --no-create-home stratai
USER stratai
CMD ["sh", "-c", "API_HOST=0.0.0.0 API_PORT=${PORT:-8080} exec python -m api"]
