FROM nginx:1.27-alpine
# The config is baked into the image (not bind-mounted) so chaos/break_nginx.sh
# can corrupt it inside the container without touching the repository.
RUN rm -f /etc/nginx/conf.d/default.conf && mkdir -p /var/log/nginx-demo
COPY nginx.conf /etc/nginx/nginx.conf
COPY default.conf /etc/nginx/conf.d/default.conf
