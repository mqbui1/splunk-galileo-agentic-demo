FROM python:3.11-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY load_gen.py .

ENV PYTHONUNBUFFERED=1

CMD ["python", "load_gen.py"]
