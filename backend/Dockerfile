
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN useradd -m app && mkdir -p /data/uploads && chown -R app /data
USER app

ENV UPLOAD_DIR=/data/uploads

EXPOSE 5000

CMD ["sh", "-c", "exec gunicorn -b 0.0.0.0:${PORT:-5000} -w 1 --access-logfile - run:app"]