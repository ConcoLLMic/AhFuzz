FROM aflplusplus:latest
ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y \
    build-essential \
    wget \
    curl \
    git \
    autoconf \
    libtool \
    pkg-config \
    cmake \
    python3 \
    python3-pip \
    ca-certificates \
    lcov \
    xxd \
    unzip \
    automake \
    build-essential \
    gcc \
    g++ \
    zlib1g \
    make

WORKDIR /

# Copy afl-cov from the git submodule (run `git submodule update --init` first)
COPY afl-cov /afl-cov
COPY afl-cov.patch /tmp/afl-cov.patch

# Apply our patch and install afl-cov
RUN cd /afl-cov && patch -p1 < /tmp/afl-cov.patch && make install && rm -rf /afl-cov /tmp/afl-cov.patch

# Copy the concolic agent from local source (anonymized)
COPY . /concolic-agent

WORKDIR /concolic-agent

# use --break-system-packages to install packages due to the security issue of the pip package manager
# use --ignore-installed to avoid conflicts with system-installed packages like PyYAML
RUN pip install --break-system-packages --ignore-installed -r requirements.txt
RUN pip install --break-system-packages --ignore-installed -r requirements-dev.txt
