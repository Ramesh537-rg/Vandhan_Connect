FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd -m app && mkdir -p /data/uploads && chown -R app /data
USER app
ENV UPLOAD_DIR=/data/uploads
EXPOSE 5000
CMD ["gunicorn", "-b", "0.0.0.0:5000", "-w", "3", "--access-logfile", "-", "run:app"]
