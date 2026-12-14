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

FROM jellyfin/jellyfin@sha256:357724bf0ae27a672c7cbaa899db2d9abeb13dbd8657ccce750258a4c059d037
USER root
RUN apt-get update && apt-get install -y --no-install-recommends nginx supervisor curl \
    && rm -rf /var/lib/apt/lists/* /etc/nginx/sites-enabled/default \
    && groupadd -g 17001 panel && useradd --system -u 17001 -g panel -d /srv -s /usr/sbin/nologin panel \
    && if ! getent group 1000 >/dev/null; then groupadd -g 1000 media; fi \
    && if ! getent passwd 1000 >/dev/null; then useradd -u 1000 -g 1000 -d /config -s /usr/sbin/nologin media; fi \
    && install -d -o panel -g panel -m 0750 /data/panel \
    && install -d -o 1000 -g 1000 /config /cache \
    && install -d -o root -g panel -m 0750 /run/homeserver \
    && sed -i 's|access_log /var/log/nginx/access.log;|access_log /dev/stdout;|; s|error_log /var/log/nginx/error.log;|error_log /dev/stderr;|' /etc/nginx/nginx.conf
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
ENTRYPOINT ["/usr/bin/supervisord", "-c", "/etc/homeserver-supervisor.conf"]
