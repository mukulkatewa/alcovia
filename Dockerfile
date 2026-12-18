FROM python:3.12-slim
WORKDIR /srv
COPY app ./app
COPY data ./data
ENV PORT=8000 HOST=0.0.0.0
EXPOSE 8000
CMD ["python", "-m", "app"]
