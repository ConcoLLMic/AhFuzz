# AFL++ Dockerfile - Adapted for SymSan Hybrid Fuzzing
# Base: Ubuntu 24.04 (Noble) | LLVM: 14 | Features: TCMalloc enabled

FROM ubuntu:noble AS aflplusplus

# Prevent interactive prompts during apt installs
ENV DEBIAN_FRONTEND=noninteractive
ENV TZ=Etc/UTC

# We added 'libgoogle-perftools-dev' for SymSan+AFL to work, which has a dependency on libllvm14 and several other libraries, hence LLVM14 instead of 16
RUN apt-get update && apt-get full-upgrade -y && \
    apt-get install -y --no-install-recommends \
    build-essential \
    python3-dev \
    python3-setuptools \
    python3-pip \
    python3-venv \
    automake \
    cmake \
    git \
    flex \
    bison \
    libglib2.0-dev \
    libpixman-1-dev \
    cargo \
    libgtk-3-dev \
    agrep \
    libgoogle-perftools-dev \
    libllvm14 \
    clang-14 \
    clang-tools-14 \
    llvm-14 \
    llvm-14-dev \
    llvm-14-tools \
    libc++-14-dev \
    libc++abi-14-dev \
    libclang-rt-14-dev \
    texinfo \
    wget \
    nano \
    vim \
    procps \
    ca-certificates \
    apt-utils \
    libgmp-dev \
    libmpfr-dev \
    libmpc-dev \
    gnuplot-nox \
    lcov \
    && rm -rf /var/lib/apt/lists/*

# clang point to clang-14
RUN update-alternatives --install /usr/bin/clang clang /usr/bin/clang-14 100 && \
    update-alternatives --install /usr/bin/clang++ clang++ /usr/bin/clang++-14 100 && \
    update-alternatives --install /usr/bin/llvm-config llvm-config /usr/bin/llvm-config-14 100

# environment setup for AFL++
ENV LLVM_CONFIG=llvm-config-14
ENV AFL_SKIP_CPUFREQ=1
ENV AFL_TRY_AFFINITY=1
ENV AFL_I_DONT_CARE_ABOUT_MISSING_CRASHES=1

# afl-cov
WORKDIR /
RUN git clone --depth=1 https://github.com/vanhauser-thc/afl-cov && \
    (cd afl-cov && make install) && rm -rf afl-cov

# We use source-only build to avoid compiling QEMU/Unicorn to save time/space unless you specifically need binary-only fuzzing.
WORKDIR /workdir
RUN git clone --depth=1 https://github.com/AFLplusplus/AFLplusplus /workdir/aflpp

WORKDIR /workdir/aflpp
RUN CC=clang-14 CXX=clang++-14 make source-only && \
    make install

# python helpers (gcovr, etc.)
RUN python3 -m pip install gcovr==6.0 tqdm --break-system-packages

CMD ["/bin/bash"]
