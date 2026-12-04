FROM python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN apt-get update \
    && apt-get install -y --no-install-recommends patch bash less \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY repo.tar /tmp/repo.tar
RUN tar -xf /tmp/repo.tar -C /app && rm /tmp/repo.tar
RUN python -m pip install --no-cache-dir -e . pytest==9.2.0
COPY pytest_probe.py test_feature.py /checks/
