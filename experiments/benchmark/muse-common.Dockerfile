FROM ubuntu:16.04
LABEL maintainers="Anonymous"

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y \
    wget vim git python python-pip python-dev build-essential \
    autoconf automake libtool sudo zlib1g-dev libncurses5-dev \
    libglib2.0-dev libdbus-1-3 flex bison libdbus-1-dev \
    libibverbs-dev libssl-dev libcurl4-gnutls-dev libexpat1-dev \
    gettext unzip software-properties-common \
    && rm -rf /var/lib/apt/lists/*

RUN apt-get update && apt-get install -y \
    llvm-4.0 llvm-4.0-dev clang-4.0 \
    && rm -rf /var/lib/apt/lists/*

RUN update-alternatives --install /usr/bin/clang clang /usr/bin/clang-4.0 100 && \
    update-alternatives --install /usr/bin/clang++ clang++ /usr/bin/clang++-4.0 100 && \
    update-alternatives --install /usr/bin/llvm-config llvm-config /usr/bin/llvm-config-4.0 100 && \
    update-alternatives --install /usr/bin/llvm-link llvm-link /usr/bin/llvm-link-4.0 100 && \
    update-alternatives --install /usr/bin/opt opt /usr/bin/opt-4.0 100

RUN wget https://github.com/Kitware/CMake/releases/download/v3.12.4/cmake-3.12.4-Linux-x86_64.sh && \
    chmod +x cmake-3.12.4-Linux-x86_64.sh && \
    ./cmake-3.12.4-Linux-x86_64.sh --skip-license --prefix=/usr/local && \
    rm cmake-3.12.4-Linux-x86_64.sh

RUN pip install --upgrade pip==20.3.4 && \
    pip install psutil wllvm virtualenv numpy pandas scikit-learn matplotlib seaborn termcolor gcovr==3.3 && \
    apt-get update && apt-get install -y python-tk && rm -rf /var/lib/apt/lists/*

WORKDIR /root/work
RUN mkdir -p /root/work/muse

WORKDIR /root/work
RUN git clone https://github.com/RiS3-Lab/muse.git && \
    cd muse && \
    git config --file=.gitmodules submodule.AFL.url https://github.com/google/AFL.git && \
    git config --file=.gitmodules submodule.qsym.url https://github.com/sslab-gatech/qsym.git && \
    git config --file=.gitmodules submodule.svf-muse.url https://github.com/evanmak/svf-muse.git && \
    git submodule sync && \
    git submodule update --init --recursive

RUN sed -i 's|PIN = find_pin()|PIN = "/root/work/muse/qsym/third_party/pin/pin.sh"|' muse/coordinator/SEs/qsym_conf.py
RUN sed -i 's/-t 100\+/-t 2000/g' muse/coordinator/Fuzzers/afl.py

WORKDIR /root/work/muse/qsym/third_party
RUN wget -O pin-2.14-71313-gcc.4.4.7-linux.tar.gz "http://web.archive.org/web/20150831032306/http://software.intel.com/sites/landingpage/pintool/downloads/pin-2.14-71313-gcc.4.4.7-linux.tar.gz" && \
    tar -xzf pin-2.14-71313-gcc.4.4.7-linux.tar.gz && \
    rm pin-2.14-71313-gcc.4.4.7-linux.tar.gz && \
    ln -s pin-2.14-71313-gcc.4.4.7-linux pin

WORKDIR /root/work/muse/qsym
ENV PIN_ROOT=/root/work/muse/qsym/third_party/pin
RUN pip install -e .

WORKDIR /root/work/muse/AFL
RUN sed -i -e '/MAP_SIZE_POW2       16/ s/MAP_SIZE_POW2.*/MAP_SIZE_POW2       20/' config.h && \
    make clean && make && cd llvm_mode && make

WORKDIR /root/work/muse/DynInstr
RUN sed -i 's/const char\* getPassName() const override/StringRef getPassName() const override/' dyn-instr-pass.so.cc && \
    make clean && make

WORKDIR /root/work
RUN python - <<'EOF'
import io
import os
p = os.path.join('muse', 'coordinator', 'EdgeOracles', 'random_oracle.py')
with io.open(p, 'r', encoding='utf-8') as f:
    s = f.read()
old = "        total_execs = float(raw_data['0']['inputs'])\n"
new = "        if not raw_data:\n            return []\n        key0 = list(raw_data.keys())[0]\n        total_execs = float(raw_data[key0]['inputs'])\n"
if old in s:
    s = s.replace(old, new)
    with io.open(p, 'w', encoding='utf-8') as f:
        f.write(s)
EOF

ENV AFL_PATH=/root/work/muse/AFL
ENV PATH=$AFL_PATH:$PATH:/usr/local/bin
ENV LD_LIBRARY_PATH=/usr/local/lib:$LD_LIBRARY_PATH
ENV LLVM_COMPILER=clang
ENV CC=clang
ENV CXX=clang++
ENV AFL_I_DONT_CARE_ABOUT_MISSING_CRASHES=1
ENV AFL_SKIP_CPUFREQ=1
ENV AFL_NO_AFFINITY=1

RUN mkdir -p /shared/input /shared/output /shared/muse-cfg /muse
RUN ln -s /root/work/muse/coordinator/moriarty.py /muse/coordinator.py
COPY . /concolic-agent

CMD ["/bin/bash"]
