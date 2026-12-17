ARG AIRFLOW_VERSION=3.4.1
ARG PYTHON_VERSION=3.12
FROM apache/airflow:${AIRFLOW_VERSION}-python${PYTHON_VERSION}

ARG AIRFLOW_VERSION
ARG PYTHON_VERSION
COPY requirements/airflow.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
      --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-${AIRFLOW_VERSION}/constraints-${PYTHON_VERSION}.txt"

# Pipeline code is baked in for reproducible images; docker-compose also mounts
# ./src, ./sql and ./dags over these paths so local edits apply without a rebuild.
COPY --chown=airflow:root src /opt/airflow/src
COPY --chown=airflow:root sql /opt/airflow/sql
ENV PYTHONPATH=/opt/airflow/src
