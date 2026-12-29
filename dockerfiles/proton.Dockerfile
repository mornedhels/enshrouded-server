FROM steamcmd/steamcmd:ubuntu-26@sha256:5183fd7175d4f12daa1192c95afac9990a13cc7f1afa5cf02df2f18bf17e5df7 AS builder

# Update both values together, the checksum is listed as digest on the github release asset
ARG GE_PROTON_VERSION="11-20"
ARG GE_PROTON_SHA256="7a5212a5ef8329daebd726afa45db6281f8e9d7d7b1f9da17db3020f8c22bff1"

# Install prerequisites
RUN dpkg --add-architecture i386 \
    && apt-get update \
    && DEBIAN_FRONTEND="noninteractive" apt-get install -y --no-install-recommends \
        curl \
        tar \
        dbus \
        python3 \
        python3-pip \
    && apt autoremove --purge && apt clean \
    && rm -rf /var/lib/apt/lists/* /tmp/* /var/tmp/*

# install proton (without wine-mono and wine-gecko, the server uses neither .NET nor an embedded browser)
RUN curl -fsSLO "https://github.com/GloriousEggroll/proton-ge-custom/releases/download/GE-Proton${GE_PROTON_VERSION}/GE-Proton${GE_PROTON_VERSION}-x86_64.tar.gz" \
    && echo "${GE_PROTON_SHA256}  GE-Proton${GE_PROTON_VERSION}-x86_64.tar.gz" | sha256sum -c - \
    && mkdir -p /tmp/proton \
    && tar -xzf GE-Proton*.tar.gz -C /tmp/proton --strip-components=1 \
    && rm GE-Proton*.* \
    && rm -r /tmp/proton/files/share/wine/mono /tmp/proton/files/share/wine/gecko \
    && rm -f /etc/machine-id \
    && dbus-uuidgen --ensure=/etc/machine-id

# Install the player-query dependency into a separate root, so the final image does not need pip
RUN python3 -m pip install --no-cache-dir --break-system-packages --root /tmp/python-a2s python-a2s==1.4.2


FROM steamcmd/steamcmd:ubuntu-26@sha256:5183fd7175d4f12daa1192c95afac9990a13cc7f1afa5cf02df2f18bf17e5df7
LABEL maintainer="docker@mornedhels.de"

# Remove pebble (unused service manager of the ubuntu base image, its go stdlib causes CVE findings)
RUN rm -f /usr/bin/pebble

# Install dependencies
RUN dpkg --add-architecture i386 \
    && apt-get update \
    && DEBIAN_FRONTEND="noninteractive" apt-get install -y --no-install-recommends \
        curl \
        supervisor \
        cron \
        rsyslog \
        jq \
        zip \
        python3 \
        libfreetype6 \
        libfreetype6:i386 \
        libvulkan1 \
    && apt autoremove --purge && apt clean \
    && rm -rf /var/lib/apt/lists/* /tmp/* /var/tmp/*

# Player-query dependency, the import verifies that the python versions of both stages match
COPY --from=builder /tmp/python-a2s/usr/local /usr/local
RUN python3 -c "import a2s"

# MISC (the default rsyslog rules are removed, they duplicate all logs to /var/log/syslog without rotation)
RUN mkdir -p /usr/local/etc /var/log/supervisor /var/run/enshrouded /usr/local/etc/supervisor/conf.d/ /opt/enshrouded /home/enshrouded/.steam/sdk32 /home/enshrouded/.steam/sdk64 /home/enshrouded/.config/protonfixes /home/enshrouded/.cache/protonfixes \
    && groupadd -g "${PGID:-4711}" -o enshrouded \
    && useradd -g "${PGID:-4711}" -u "${PUID:-4711}" -o --create-home enshrouded \
    && ln -f /root/.steam/sdk32/steamclient.so /home/enshrouded/.steam/sdk32/steamclient.so \
    && ln -f /root/.steam/sdk64/steamclient.so /home/enshrouded/.steam/sdk64/steamclient.so \
    && sed -i '/imklog/s/^/#/' /etc/rsyslog.conf \
    && rm -f /etc/rsyslog.d/50-default.conf \
    && rm -rf /var/lib/apt/lists/* /tmp/* /var/tmp/*

COPY --from=builder /tmp/proton /usr/local/bin
COPY --from=builder /etc/machine-id /etc/machine-id

COPY ../supervisord.conf /etc/supervisor/supervisord.conf
COPY --chmod=755 ../scripts/default/* ../scripts/proton/* /usr/local/etc/enshrouded/

WORKDIR /usr/local/etc/enshrouded
CMD ["/usr/local/etc/enshrouded/bootstrap"]
ENTRYPOINT []
