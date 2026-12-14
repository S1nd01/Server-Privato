FROM node:22-alpine AS web
WORKDIR /work
COPY src/frontend/package*.json ./frontend/
COPY src/hero/package*.json ./hero/
RUN npm ci --no-audit --no-fund --prefix frontend && npm ci --no-audit --no-fund --prefix hero
COPY src/frontend/ ./frontend/
COPY src/hero/ ./hero/
RUN npm run build --prefix frontend && npm run build --prefix hero

FROM python:3.12-slim-trixie AS api
COPY src/backend/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

FROM binwiederhier/ntfy@sha256:59250e1d8be2ee2186c4560322f625faef22ace380331f05b63f8842dbd62602 AS ntfy
FROM syncthing/syncthing@sha256:2b71da7c0d0a91a6ae5285ad079226fecc0a365d08b27720e1f7037b018f7546 AS sync

FROM tailscale/tailscale@sha256:72c1e19e0aedca96b8533bbb0b4368564410ff20b17e53b804eb6c1f04a31be4 AS tailscale

FROM jellyfin/jellyfin@sha256:357724bf0ae27a672c7cbaa899db2d9abeb13dbd8657ccce750258a4c059d037
USER root
RUN apt-get update && apt-get install -y --no-install-recommends nginx supervisor curl \
    && rm -rf /var/lib/apt/lists/* /etc/nginx/sites-enabled/default \
    && groupadd -g 17001 panel && useradd --system -u 17001 -g panel -d /srv -s /usr/sbin/nologin panel \
    && if ! getent group 1000 >/dev/null; then groupadd -g 1000 media; fi \
    && if ! getent passwd 1000 >/dev/null; then useradd -u 1000 -g 1000 -d /config -s /usr/sbin/nologin media; fi \
    && groupadd -g 17002 notifications && useradd -u 17002 -g notifications -d /var/lib/ntfy -s /usr/sbin/nologin notifications \
    && groupadd -g 17003 syncsvc && useradd -u 17003 -g syncsvc -d /var/lib/host-sync -s /usr/sbin/nologin syncsvc \
    && groupadd -g 17004 tailsvc && useradd -u 17004 -g tailsvc -d /var/lib/host-tailscale -s /usr/sbin/nologin tailsvc \
    && install -d -o tailsvc -g tailsvc -m 0700 /var/lib/host-tailscale /run/host-tailscale \
    && install -d -o notifications -g notifications -m 0750 /var/lib/ntfy \
    && install -d -o syncsvc -g syncsvc -m 0700 /var/lib/host-sync \
    && install -d -o panel -g panel -m 0750 /data/panel \
    && install -d -o 1000 -g 1000 /config /cache \
    && install -d -o root -g panel -m 0750 /run/homeserver \
    && sed -i 's|access_log /var/log/nginx/access.log;|access_log /dev/stdout;|; s|error_log /var/log/nginx/error.log;|error_log /dev/stderr;|' /etc/nginx/nginx.conf
COPY --from=tailscale /usr/local/bin/tailscale /usr/local/bin/tailscale
COPY --from=tailscale /usr/local/bin/tailscaled /usr/local/bin/tailscaled
COPY --chmod=755 host/tailscale-start.sh /usr/local/bin/host-tailscale-start
COPY --chmod=755 host/tailscale-serve.sh /usr/local/bin/host-tailscale-serve
COPY --from=ntfy /usr/bin/ntfy /usr/local/bin/ntfy
COPY --from=sync /bin/syncthing /usr/local/bin/syncthing
COPY host/ntfy.yml /etc/ntfy/server.yml
COPY host/sync_start.py /srv/host_sync_start.py
COPY --from=api /usr/local/ /usr/local/
COPY --from=web /work/frontend/dist/ /usr/share/nginx/html/
COPY --from=web /work/hero/dist/ /usr/share/nginx/html/hero/
COPY nginx/default.conf /etc/nginx/conf.d/panel.conf
COPY nginx/security-headers.conf /etc/nginx/security-headers.conf
RUN sed -i 's|http://backend:8000|http://127.0.0.1:8000|' /etc/nginx/conf.d/panel.conf
COPY src/backend/app/ /srv/app/
COPY host/panel.py /srv/host_panel.py
COPY host/control.py /srv/host_control.py
COPY host/supervisord.conf /etc/homeserver-supervisor.conf
ENV PYTHONPATH=/srv PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv
COPY --chmod=755 host/entrypoint.sh /usr/local/bin/host-entrypoint
ENTRYPOINT ["/usr/local/bin/host-entrypoint"]
