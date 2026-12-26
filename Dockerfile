FROM python:3.12-slim
WORKDIR /app
COPY lab.py test_lab.py ./
ENV PYTHONDONTWRITEBYTECODE=1
USER 10001
RUN python -m unittest
ENTRYPOINT ["python","lab.py"]
