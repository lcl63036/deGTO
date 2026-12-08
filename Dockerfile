# ---------- 运行镜像 ----------
# 直接使用仓库中已构建的 frontend/dist，避免 1G 内存实例在服务器上构建前端时 OOM
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_HOST=0.0.0.0 \
    LOCAL_DIRECT=0

WORKDIR /app
COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/ ./backend/
COPY frontend/dist ./frontend/dist

EXPOSE 8003
CMD ["sh", "-c", "cd /app/backend && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8003} --workers 1"]
