# FPBInject WebServer image.
#
#   docker build -t fpbinject .
#   docker run --rm -p 5500:5500 --device /dev/ttyUSB0 -v fpbinject-data:/data fpbinject
#
# The server runs with token auth: a request from the host reaches the
# container from the Docker gateway, not from loopback, so the page needs the
# token printed in the container log (open http://localhost:5500/?token=...).
#
# What is inside: the server, gdb-multiarch and the ARM binutils (nm, objdump,
# addr2line, strings) for reading the firmware ELF. There is no compiler, so
# compiling a patch needs one of:
#   docker build --build-arg WITH_GCC=1 -t fpbinject:gcc .
#   or a toolchain mounted into the container and set as "toolchain_path".
# The serial port is not part of the image: pass it with --device (Linux).

FROM python:3.12-slim

ARG WITH_GCC=0

RUN apt-get update \
    && apt-get install -y --no-install-recommends gdb-multiarch binutils-arm-none-eabi \
    && if [ "$WITH_GCC" = "1" ]; then \
         apt-get install -y --no-install-recommends gcc-arm-none-eabi libnewlib-arm-none-eabi; \
       fi \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY Tools ./Tools
RUN pip install --no-cache-dir . && rm -rf /src

# Serial ports belong to group dialout (gid 20 on Debian); a device passed with
# --device keeps the group of the host, so add --group-add if it differs.
RUN useradd --create-home --uid 1000 --groups dialout fpbinject \
    && mkdir /data && chown fpbinject /data
USER fpbinject
WORKDIR /data
VOLUME /data

EXPOSE 5500
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:5500/api/status', timeout=3)"

# No browser and no mDNS inside a container; the settings live in /data.
ENTRYPOINT ["fpbinject-server", "--host", "0.0.0.0", "--no-browser", "--no-mdns", "--config", "/data/.fpbinject.json"]
