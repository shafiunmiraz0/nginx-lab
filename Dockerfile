# NGINX test lab with the headers-more module (same as an Ubuntu 26.04 server)
FROM ubuntu:26.04

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        nginx \
        libnginx-mod-http-headers-more-filter \
        curl \
    && rm -rf /var/lib/apt/lists/* \
    && rm -f /etc/nginx/sites-enabled/default

# Bake config + site into the image so "docker compose up --build" applies changes
COPY conf/nginx.conf   /etc/nginx/nginx.conf
COPY conf/conf.d/      /etc/nginx/conf.d/
COPY html/             /var/www/html/

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s \
    CMD curl -sf http://localhost/ || exit 1

CMD ["nginx", "-g", "daemon off;"]
