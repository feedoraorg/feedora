# The signed-in browser: Chromium driven over WebDriver by Feedora, its screen
# shown over VNC for signing in to sites. Optional, beside Feedora's own image.
FROM debian:trixie-slim

# Chromium comes from Debian, whose security updates ship each Chromium
# release; CI rebuilds this image when that version changes.
RUN apt-get update \
	&& apt-get install --yes --no-install-recommends \
		chromium chromium-driver \
		xvfb x11vnc tini \
		fonts-dejavu-core fonts-noto-cjk \
		ca-certificates \
	&& rm -rf /var/lib/apt/lists/* \
	&& groupadd --gid 1201 browser \
	&& useradd --uid 1200 --gid 1201 --home-dir /profile --no-create-home --shell /usr/sbin/nologin browser \
	&& install --directory --owner 1200 --group 1201 --mode 0700 /profile \
	&& install --directory --mode 1777 /tmp/.X11-unix \
	&& find / -xdev -type f -perm /6000 -exec chmod a-s {} + \
	&& dpkg-query --show --showformat='${Version}' chromium | tee /etc/chromium-version

# chromedriver's page marker renamed, anew at each build (rename-marker.sh).
COPY rename-marker.sh /tmp/rename-marker.sh
RUN /tmp/rename-marker.sh && rm /tmp/rename-marker.sh

COPY chromium-sandbox /etc/chromium.d/feedora-sandbox
COPY chromium-time-zone /etc/chromium.d/feedora-time-zone
COPY keymap.xkb /etc/feedora-browser/keymap.xkb
COPY entrypoint.sh /usr/local/bin/feedora-browser

LABEL org.opencontainers.image.source="https://github.com/feedoraorg/feedora" \
	org.opencontainers.image.description="Feedora's signed-in browser"

USER 1200:1201
# HOME holds no state: the profile volume keeps Chromium's own data only.
ENV HOME=/tmp DISPLAY=:99
VOLUME /profile
EXPOSE 4444 5900
ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/feedora-browser"]
