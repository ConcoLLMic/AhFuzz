FROM concolic AS bc

USER root

ENV DEBIAN_FRONTEND=noninteractive

# Install dependencies
RUN apt-get update && apt-get install -y \
    build-essential \
    autoconf \
    automake \
    libtool \
    bison \
    flex \
    wget && \
    rm -rf /var/lib/apt/lists/*

# Download and extract bc
WORKDIR /
RUN wget https://ftp.gnu.org/gnu/bc/bc-1.08.2.tar.gz && \
    tar -xzf bc-1.08.2.tar.gz && \
    rm bc-1.08.2.tar.gz

RUN cp -r bc-1.08.2 /bc-gcov && cp -r bc-1.08.2 /bc-aflplusplus


# -------------------------------------------------------------
# Build bc with GCOV
# -------------------------------------------------------------
WORKDIR /bc-gcov
# Touch autotools-generated files to prevent make from trying to regenerate them
RUN find . -name "*.m4" -exec touch {} \; && \
    touch configure aclocal.m4 Makefile.in config.h.in */Makefile.in
RUN CC=gcc CXX=g++ CFLAGS="-fprofile-arcs -ftest-coverage" CXXFLAGS="-fprofile-arcs -ftest-coverage" LDFLAGS="-fprofile-arcs -ftest-coverage" ./configure --disable-shared
RUN CC=gcc CXX=g++ CFLAGS="-fprofile-arcs -ftest-coverage" CXXFLAGS="-fprofile-arcs -ftest-coverage" LDFLAGS="-fprofile-arcs -ftest-coverage" make -j$(nproc)

RUN find . -name "*conftest*" -delete   # autoconf generated conftest files will cause gcov to fail, especially `a-conftest.gcno`


# -------------------------------------------------------------
# Build bc with AFL++
# -------------------------------------------------------------
WORKDIR /bc-aflplusplus
RUN find . -name "*.m4" -exec touch {} \; && \
    touch configure aclocal.m4 Makefile.in config.h.in */Makefile.in
RUN AFL_USE_ASAN=1 AFL_USE_UBSAN=1 CC=afl-cc CXX=afl-c++ ./configure --disable-shared
RUN AFL_USE_ASAN=1 AFL_USE_UBSAN=1 CC=afl-cc CXX=afl-c++ make -j$(nproc)

# Clean up
RUN rm -rf /bc-1.08.2

# -------------------------------------------------------------
# Prepare testing directory
# -------------------------------------------------------------

COPY ./afl_config.json /concolic-agent/afl_config.json
COPY ./seeds/in /seeds/in
COPY ./run.sh /run.sh

RUN chmod +x /run.sh

CMD ["/bin/bash"]
