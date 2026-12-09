# 资金管理 - 兼容拾光坞 N3 / N3 Plus（ARM64, RK3566）
# python:3.11-slim 为多架构镜像，自动匹配 linux/arm64 或 amd64
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Shanghai

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py ./
COPY app/ ./app/

# 应用不内置任何用户数据。存款/保单/坏账由用户自行录入，仅存于挂载的 /data 目录。
# 数据卷：数据库与登录密钥存于 /data，容器重建不丢数据
VOLUME ["/data"]

EXPOSE 8080

CMD ["python", "main.py"]
