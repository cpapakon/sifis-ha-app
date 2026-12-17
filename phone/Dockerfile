FROM alpine:3.22

RUN apk add --no-cache asterisk asterisk-sounds-en jq \
    && rm -rf /etc/asterisk && mkdir -p /etc/asterisk
COPY rootfs/ /
RUN chmod +x /run.sh /usr/local/bin/sifis-addr

CMD ["/run.sh"]
