ARG UPSTREAM_IMAGE
ARG RUNTIME_IMAGE
FROM ${UPSTREAM_IMAGE} AS upstream
FROM ${RUNTIME_IMAGE}
COPY --from=upstream /usr/share/nginx/html/ /usr/share/nginx/html/
COPY nginx.conf /etc/nginx/conf.d/default.conf
