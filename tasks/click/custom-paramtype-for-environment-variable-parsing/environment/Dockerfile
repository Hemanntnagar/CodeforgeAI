FROM python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN apt-get update && apt-get install -y --no-install-recommends patch=2.8-2+deb13u1 bash=5.2.37-2+b10 less=668-1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY repo.tar /tmp/repo.tar
RUN tar -xf /tmp/repo.tar -C /app && rm /tmp/repo.tar
RUN python -m pip install --no-cache-dir --no-deps flit_core==3.12.0 pytest==9.2.0 iniconfig==2.3.1 packaging==26.4 pluggy==1.7.0 pygments==2.21.0 && python -m pip install --no-cache-dir --no-deps --no-build-isolation -e .
RUN useradd --create-home --uid 2000 codeforge && chown -R codeforge:codeforge /app
