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

FROM ghcr.io/immich-app/immich-server@sha256:bae7664ff3aa4c2c1fcbdcdd86b40b105643c5f861f3e6a770fc760089f25862 AS immich
FROM valkey/valkey@sha256:fea8b3e67b15729d4bb70589eb03367bab9ad1ee89c876f54327fc7c6e618571 AS valkey
FROM ghcr.io/immich-app/postgres@sha256:bcf63357191b76a916ae5eb93464d65c07511da41e3bf7a8416db519b40b1c23 AS pg14
RUN set -eu; mkdir -p /pg14-compat; \
    for name in libpq.so.5 libldap-2.5.so.0 liblber-2.5.so.0 libicui18n.so.72 libicuuc.so.72 libicudata.so.72; do \
      path="$(find /usr/lib -name "$name" -print -quit)"; \
      test -n "$path"; cp -L "$path" "/pg14-compat/$name"; \
    done

FROM jellyfin/jellyfin@sha256:357724bf0ae27a672c7cbaa899db2d9abeb13dbd8657ccce750258a4c059d037
USER root
RUN apt-get update && apt-get install -y --no-install-recommends nginx supervisor curl openssl perl locales \
    && rm -rf /var/lib/apt/lists/* /etc/nginx/sites-enabled/default \
    && groupadd -g 17001 panel && useradd --system -u 17001 -g panel -d /srv -s /usr/sbin/nologin panel \
    && if ! getent group 1000 >/dev/null; then groupadd -g 1000 media; fi \
    && if ! getent passwd 1000 >/dev/null; then useradd -u 1000 -g 1000 -d /config -s /usr/sbin/nologin media; fi \
    && groupadd -g 17002 notifications && useradd -u 17002 -g notifications -d /var/lib/ntfy -s /usr/sbin/nologin notifications \
    && groupadd -g 17003 syncsvc && useradd -u 17003 -g syncsvc -d /var/lib/host-sync -s /usr/sbin/nologin syncsvc \
    && groupadd -g 17004 tailsvc && useradd -u 17004 -g tailsvc -d /var/lib/host-tailscale -s /usr/sbin/nologin tailsvc \
    && groupadd -g 17005 photos \
    && useradd -u 17005 -g photos -d /var/lib/host-pg -s /usr/sbin/nologin postgres \
    && useradd -u 17006 -g photos -d /var/lib/host-photos -s /usr/sbin/nologin photos \
    && useradd -u 17007 -g photos -d /run/host-valkey -s /usr/sbin/nologin photocache \
    && install -d -o postgres -g photos -m 0750 /var/lib/host-pg \
    && install -d -o postgres -g photos -m 0700 /run/host-postgres \
    && install -d -o photos -g photos -m 0700 /var/lib/host-photos \
    && install -d -o photocache -g photos -m 0770 /run/host-valkey \
    && ln -sf /usr/lib/jellyfin-ffmpeg/ffmpeg /usr/local/bin/ffmpeg \
    && ln -sf /usr/lib/jellyfin-ffmpeg/ffprobe /usr/local/bin/ffprobe \
    && install -d -o tailsvc -g tailsvc -m 0700 /var/lib/host-tailscale /run/host-tailscale \
    && install -d -o notifications -g notifications -m 0750 /var/lib/ntfy \
    && install -d -o syncsvc -g syncsvc -m 0700 /var/lib/host-sync \
    && install -d -o panel -g panel -m 0750 /data/panel \
    && install -d -o 1000 -g 1000 /config /cache \
    && install -d -o root -g panel -m 0750 /run/homeserver \
    && sed -i 's|access_log /var/log/nginx/access.log;|access_log /dev/stdout;|; s|error_log /var/log/nginx/error.log;|error_log /dev/stderr;|' /etc/nginx/nginx.conf
COPY --from=immich /usr/src/app/ /usr/src/app/
COPY --from=immich /usr/local/bin/node /usr/local/bin/node
COPY --from=valkey /usr/local/bin/valkey-server /usr/local/bin/valkey-server
COPY --from=pg14 /usr/lib/postgresql/14/ /usr/lib/postgresql/14/
COPY --from=pg14 /usr/share/postgresql/14/ /usr/share/postgresql/14/
COPY --from=pg14 /pg14-compat/ /opt/pg14-compat/
# Fail at image build time if a PostgreSQL tool cannot load its native libraries.
RUN set -eu; for tool in postgres initdb pg_ctl pg_isready createdb psql; do \
      libs="$(LD_LIBRARY_PATH=/opt/pg14-compat ldd "/usr/lib/postgresql/14/bin/$tool")"; \
      if printf '%s\n' "$libs" | grep -q 'not found'; then printf '%s\n' "$tool" "$libs" >&2; exit 1; fi; \
    done
COPY --chmod=755 host/postgres-start.sh /usr/local/bin/host-postgres-start
COPY --chmod=755 host/immich-start.sh /usr/local/bin/host-immich-start
COPY host/immich-config.json /etc/host-immich.json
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
