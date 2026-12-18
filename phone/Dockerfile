FROM alpine:3.22

RUN apk add --no-cache asterisk asterisk-sounds-en jq curl \
    && rm -rf /etc/asterisk && mkdir -p /etc/asterisk
COPY rootfs/ /
RUN chmod +x /run.sh /usr/local/bin/*

CMD ["/run.sh"]
