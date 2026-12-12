FROM ubuntu:20.04

# Install dependencies
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y \
    git clang-10 llvm-10-dev llvm-10-tools \
    libc++-10-dev libc++abi-10-dev \
    gcc-multilib g++-multilib \
    cmake g++ ninja-build libz3-dev python2 python3-pip zlib1g-dev libacl1-dev libpcap-dev \
    libboost-all-dev libeigen3-dev swig \
    build-essential autoconf libtool pkg-config \
    texinfo bison automake && \
    rm -rf /var/lib/apt/lists/*

RUN update-alternatives --install /usr/bin/clang clang /usr/bin/clang-10 100 && \
    update-alternatives --install /usr/bin/clang++ clang++ /usr/bin/clang++-10 100 && \
    update-alternatives --install /usr/bin/llvm-config llvm-config /usr/bin/llvm-config-10 100

RUN python3 -m pip install numpy scikit-learn z3-solver six tqdm gcovr
WORKDIR /workspace

RUN git clone https://github.com/Tricker-z/CoFuzz.git /workspace/CoFuzz && \
    cd /workspace/CoFuzz && \
    git submodule update --init --recursive && \
    ./build.sh

ENV COFUZZ_PATH=/workspace/CoFuzz
ENV PATH="${COFUZZ_PATH}/fuzzer:${COFUZZ_PATH}/trace/build:${COFUZZ_PATH}/third_party/concolic/qsym:${PATH}"
ENV AFL_SKIP_CPUFREQ=1
ENV AFL_I_DONT_CARE_ABOUT_MISSING_CRASHES=1
RUN mkdir -p /shared/input /shared/output /shared/cofuzz-cfg

# run script for it, move it out?
RUN echo '#!/bin/bash' > /cofuzz_run.sh && \
    echo 'set -e' >> /cofuzz_run.sh && \
    echo '' >> /cofuzz_run.sh && \
    echo 'INPUT=/shared/input' >> /cofuzz_run.sh && \
    echo 'OUTPUT=/shared/output' >> /cofuzz_run.sh && \
    echo 'CFG_FILE=/shared/cofuzz-cfg/bc.cfg' >> /cofuzz_run.sh && \
    echo 'FUZZ_CMD="$1"' >> /cofuzz_run.sh && \
    echo 'TIMEOUT="${2:-60}"' >> /cofuzz_run.sh && \
    echo '' >> /cofuzz_run.sh && \
    echo '# Create configuration file if not exists' >> /cofuzz_run.sh && \
    echo 'if [ ! -f "$CFG_FILE" ]; then' >> /cofuzz_run.sh && \
    echo '    mkdir -p $(dirname "$CFG_FILE")' >> /cofuzz_run.sh && \
    echo '    cat > "$CFG_FILE" << EOC' >> /cofuzz_run.sh && \
    echo '[put]' >> /cofuzz_run.sh && \
    echo 'cohuzz_bin=/bc-cofuzz-concolic/bc/bc' >> /cofuzz_run.sh && \
    echo 'trace_bin=/bc-cofuzz-trace/bc/bc' >> /cofuzz_run.sh && \
    echo 'argument=@@' >> /cofuzz_run.sh && \
    echo 'EOC' >> /cofuzz_run.sh && \
    echo 'fi' >> /cofuzz_run.sh && \
    echo '' >> /cofuzz_run.sh && \
    echo 'echo "Starting CoFuzz with timeout: $TIMEOUT seconds"' >> /cofuzz_run.sh && \
    echo 'echo "Configuration file: $CFG_FILE"' >> /cofuzz_run.sh && \
    echo '' >> /cofuzz_run.sh && \
    echo '# Start AFL++ fuzzer in background' >> /cofuzz_run.sh && \
    echo 'cd /workspace/CoFuzz' >> /cofuzz_run.sh && \
    echo 'timeout $TIMEOUT fuzzer/afl-fuzz -S afl -m none -i $INPUT -o $OUTPUT -- $FUZZ_CMD &' >> /cofuzz_run.sh && \
    echo 'AFL_PID=$!' >> /cofuzz_run.sh && \
    echo '' >> /cofuzz_run.sh && \
    echo '# Wait a moment for AFL to start' >> /cofuzz_run.sh && \
    echo 'sleep 5' >> /cofuzz_run.sh && \
    echo '' >> /cofuzz_run.sh && \
    echo '# Start CoFuzz coordinator' >> /cofuzz_run.sh && \
    echo 'timeout $TIMEOUT python3 src/cofuzz.py -o $OUTPUT -a afl -c $CFG_FILE &' >> /cofuzz_run.sh && \
    echo 'COFUZZ_PID=$!' >> /cofuzz_run.sh && \
    echo '' >> /cofuzz_run.sh && \
    echo '# Wait for both processes' >> /cofuzz_run.sh && \
    echo 'wait $AFL_PID' >> /cofuzz_run.sh && \
    echo 'wait $COFUZZ_PID' >> /cofuzz_run.sh && \
    echo '' >> /cofuzz_run.sh && \
    echo 'echo "CoFuzz execution completed"' >> /cofuzz_run.sh && \
    chmod +x /cofuzz_run.sh

WORKDIR /
