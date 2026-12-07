"""PyInstaller 打包入口：以包方式导入 app.main 并启动服务。"""
import uvicorn

from app.config import APP_HOST, APP_PORT
from app.main import app

if __name__ == "__main__":
    uvicorn.run(app, host=APP_HOST, port=APP_PORT)
