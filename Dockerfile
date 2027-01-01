FROM python:3.13-slim AS build
RUN apt-get update && apt-get install -y --no-install-recommends g++ \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY circuit_breaker.cpp .
RUN g++ -std=c++17 -O3 -fPIC -shared -pthread circuit_breaker.cpp -o libcircuit.so

FROM python:3.13-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 CB_LIB_PATH=/usr/local/lib/libcircuit.so
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
COPY --from=build /src/libcircuit.so /usr/local/lib/libcircuit.so
EXPOSE 8000
# Avoid synchronous per-request access-log writes on the hot path.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--backlog", "2048"]
