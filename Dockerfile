# Quantum Shield Chain düğüm imajı
#
# 1. aşama: liboqs'u (C) kaynaktan derler ve Python paketini sanal ortama kurar.
# 2. aşama: yalnızca derlenmiş kütüphaneyi ve sanal ortamı içeren ince imaj.

ARG PYTHON_VERSION=3.12

# Tam python imajı derleyici ve git içerir; cmake/ninja PyPI'den gelir
# (apt deposuna ihtiyaç yok).
FROM python:${PYTHON_VERSION} AS build
ARG LIBOQS_VERSION=0.16.0
# Yalnızca projenin kullandığı algoritmalar derlenir (derleme ~10 kat kısalır).
# Tüm algoritmalar için: --build-arg LIBOQS_ALGS=
ARG LIBOQS_ALGS="KEM_ml_kem_512;KEM_ml_kem_768;KEM_ml_kem_1024;SIG_ml_dsa_44;SIG_ml_dsa_65;SIG_ml_dsa_87"
RUN pip install --no-cache-dir cmake ninja

# liboqs-python 0.16.x, liboqs 0.16.0 ile eşleşir.
RUN git clone --depth 1 --branch ${LIBOQS_VERSION} https://github.com/open-quantum-safe/liboqs /tmp/liboqs \
 && cmake -S /tmp/liboqs -B /tmp/liboqs/build -G Ninja \
      -DCMAKE_BUILD_TYPE=Release \
      -DBUILD_SHARED_LIBS=ON \
      -DOQS_BUILD_ONLY_LIB=ON \
      -DOQS_DIST_BUILD=ON \
      ${LIBOQS_ALGS:+"-DOQS_MINIMAL_BUILD=${LIBOQS_ALGS}"} \
      -DCMAKE_INSTALL_PREFIX=/opt/oqs \
 && cmake --build /tmp/liboqs/build \
 && cmake --install /tmp/liboqs/build \
 && rm -rf /tmp/liboqs

ENV OQS_INSTALL_PATH=/opt/oqs
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
WORKDIR /src
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir ".[web]" \
 && python -c "import oqs; print('liboqs', oqs.oqs_version())"

FROM python:${PYTHON_VERSION}-slim
LABEL org.opencontainers.image.title="quantumshield-chain" \
      org.opencontainers.image.description="Kafes tabanlı kriptografi ile korunan blok zinciri düğümü" \
      org.opencontainers.image.licenses="MIT"
COPY --from=build /opt/oqs /opt/oqs
COPY --from=build /opt/venv /opt/venv
ENV OQS_INSTALL_PATH=/opt/oqs \
    LD_LIBRARY_PATH=/opt/oqs/lib \
    PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1
RUN useradd --create-home --uid 10001 qsc && mkdir /data && chown qsc /data
USER qsc
WORKDIR /data
VOLUME ["/data"]
EXPOSE 9333 8000
# liboqs gerçekten yüklenebiliyor mu? (derleme gerekmeden)
RUN python -c "import oqs; assert oqs.oqs_version()"
ENTRYPOINT ["qsc-node"]
CMD ["--dev", "--host", "0.0.0.0", "--db", "/data/node.db"]
