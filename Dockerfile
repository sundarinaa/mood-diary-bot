FROM python:3.13-slim
WORKDIR /app
COPY bot.py avatar.jpg cover.jpg ./
ENV DATA_DIR=/data PYTHONUNBUFFERED=1
CMD ["python","bot.py"]
