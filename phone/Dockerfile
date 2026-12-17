FROM alpine:3.22

RUN apk add --no-cache asterisk asterisk-sounds-en jq curl \
    && rm -rf /etc/asterisk && mkdir -p /etc/asterisk
COPY rootfs/ /
RUN chmod +x /run.sh /usr/local/bin/sifis-addr /usr/local/bin/ha-event

CMD ["/run.sh"]
