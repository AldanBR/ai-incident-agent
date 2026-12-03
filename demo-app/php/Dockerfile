FROM php:8.3-fpm-alpine
RUN rm -f /usr/local/etc/php-fpm.d/www.conf /usr/local/etc/php-fpm.d/zz-docker.conf \
    && mkdir -p /var/log/php /var/www/data \
    && chown www-data:www-data /var/log/php /var/www/data
COPY php-fpm.conf /usr/local/etc/php-fpm.d/www.conf
COPY app/ /var/www/html/
