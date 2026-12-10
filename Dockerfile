FROM python:3.11-slim
WORKDIR /work
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/work/src
COPY . /work
EXPOSE 8080
ENTRYPOINT ["python3", "-m", "motion_codes", "--db", "/bench/workshop.sqlite3"]
CMD ["serve", "--host", "0.0.0.0"]
