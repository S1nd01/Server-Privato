ARG UPSTREAM_IMAGE
ARG RUNTIME_IMAGE
FROM ${UPSTREAM_IMAGE} AS upstream
FROM ${RUNTIME_IMAGE}
RUN apk add --no-cache --upgrade 'busybox>=1.37.0-r35' 'busybox-binsh>=1.37.0-r35' 'ssl_client>=1.37.0-r35'
COPY --from=upstream /usr/share/nginx/html/ /usr/share/nginx/html/
COPY nginx.conf /etc/nginx/conf.d/default.conf
