FROM steamcmd/steamcmd:ubuntu-26@sha256:5183fd7175d4f12daa1192c95afac9990a13cc7f1afa5cf02df2f18bf17e5df7 AS builder

# Install prerequisites
RUN apt-get update \
    && DEBIAN_FRONTEND="noninteractive" apt-get install -y --no-install-recommends \
        python3 \
        python3-pip \
    && rm -rf /var/lib/apt/lists/*

# Install the player-query dependency into a separate root, so the final image does not need pip
RUN python3 -m pip install --no-cache-dir --break-system-packages --root /tmp/python-a2s python-a2s==1.4.2


FROM steamcmd/steamcmd:ubuntu-26@sha256:5183fd7175d4f12daa1192c95afac9990a13cc7f1afa5cf02df2f18bf17e5df7
LABEL maintainer="docker@mornedhels.de"

# Remove pebble (unused service manager of the ubuntu base image, its go stdlib causes CVE findings)
RUN rm -f /usr/bin/pebble

# Install prerequisites
RUN apt-get update \
    && DEBIAN_FRONTEND="noninteractive" apt-get install -y --no-install-recommends \
        curl \
        supervisor \
        cron \
        rsyslog \
        jq \
        zip \
        python3 \
    && apt autoremove --purge && apt clean \
    && rm -rf /var/lib/apt/lists/* /tmp/* /var/tmp/*

# Install wine (the trailing "-" excludes ipp-usb, an unused usb printer daemon pulled in as recommendation)
ARG WINE_BRANCH=stable
RUN dpkg --add-architecture i386 \
    && mkdir -pm755 /etc/apt/keyrings \
    && curl -fsSL https://dl.winehq.org/wine-builds/winehq.key -o /etc/apt/keyrings/winehq-archive.asc \
    && CODENAME=$(. /etc/os-release && echo "$VERSION_CODENAME") \
    && curl -fsSL "https://dl.winehq.org/wine-builds/ubuntu/dists/${CODENAME}/winehq-${CODENAME}.sources" \
       | sed 's/winehq-archive\.key/winehq-archive.asc/' > "/etc/apt/sources.list.d/winehq-${CODENAME}.sources" \
    && apt update && DEBIAN_FRONTEND="noninteractive" apt -y --install-recommends install wine-${WINE_BRANCH} ipp-usb- \
    && ln -s /opt/wine-$WINE_BRANCH/bin/* /usr/local/bin/ \
    && apt autoremove --purge -y && apt clean \
    && rm -rf /var/lib/apt/lists/* /tmp/* /var/tmp/*

# Player-query dependency, the import verifies that the python versions of both stages match
COPY --from=builder /tmp/python-a2s/usr/local /usr/local
RUN python3 -c "import a2s"

# Install winetricks (unused)
RUN curl -o /tmp/winetricks https://raw.githubusercontent.com/Winetricks/winetricks/master/src/winetricks \
    && chmod +x /tmp/winetricks && install -m 755 /tmp/winetricks /usr/local/bin/winetricks \
    && rm -rf /tmp/*

# MISC
RUN mkdir -p /usr/local/etc /var/log/supervisor /var/run/enshrouded /usr/local/etc/supervisor/conf.d/ /opt/enshrouded /home/enshrouded/.steam \
    && groupadd -g "${PGID:-4711}" -o enshrouded \
    && useradd -g "${PGID:-4711}" -u "${PUID:-4711}" -o --create-home enshrouded \
    && sed -i '/imklog/s/^/#/' /etc/rsyslog.conf \
    && rm -rf /var/lib/apt/lists/* /tmp/* /var/tmp/*

COPY ../supervisord.conf /etc/supervisor/supervisord.conf
COPY --chmod=755 ../scripts/default/* ../scripts/wine/* /usr/local/etc/enshrouded/

WORKDIR /usr/local/etc/enshrouded
CMD ["/usr/local/etc/enshrouded/bootstrap"]
ENTRYPOINT []
