# Il "computer tutto suo" di Instinctt: Ubuntu isolato con schermo virtuale
# (Xvfb), desktop leggero (fluxbox), Chromium di Playwright, shell e file propri.
# Costruito in automatico alla prima attivazione (/sandbox on): serve solo Docker.
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive DISPLAY=:99 LANG=C.UTF-8 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers
RUN apt-get update && apt-get install -y --no-install-recommends \
      xvfb fluxbox x11vnc novnc websockify xdotool scrot imagemagick \
      python3 python3-pip python3-venv curl ca-certificates git sudo nano \
      build-essential fonts-dejavu fonts-liberation procps \
    && python3 -m venv /opt/pw && /opt/pw/bin/pip install --no-cache-dir playwright \
    && /opt/pw/bin/playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*
COPY entrypoint.sh start-viewer stop-viewer browser /usr/local/bin/
RUN chmod +x /usr/local/bin/entrypoint.sh /usr/local/bin/start-viewer \
      /usr/local/bin/stop-viewer /usr/local/bin/browser
WORKDIR /root
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
