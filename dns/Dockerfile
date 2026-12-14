FROM pihole/pihole@sha256:d34134716fc32038b052a8674c7c6879e0ff21f0e6d8af345166fffa2c27c113

RUN apk add --no-cache unbound
COPY unbound/unbound.conf /etc/unbound/homeserver.conf
RUN sed -i -e 's/^  interface: 0\.0\.0\.0$/  interface: 127.0.0.1/' \
        -e '/^  access-control: 10\.89\.53\.0\/28 allow$/d' \
        /etc/unbound/homeserver.conf \
    && unbound-checkconf /etc/unbound/homeserver.conf
COPY --chmod=755 dns/entrypoint.sh /usr/local/bin/homeserver-dns
ENTRYPOINT ["/usr/local/bin/homeserver-dns"]
