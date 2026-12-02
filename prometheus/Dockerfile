# Prometheus, Alertmanager e node_exporter (binários oficiais do GitHub, verificados por SHA-256).
# Uma só imagem para os três; cada contentor corre um deles (ver docker-compose.yml, perfil "prometheus").
FROM python:3.12-slim

ADD --checksum=sha256:e811827af26d822afb09a4f28314f61b618b12cff5369835a67f674d8b46f39a \
    https://github.com/prometheus/prometheus/releases/download/v3.5.0/prometheus-3.5.0.linux-amd64.tar.gz /tmp/
ADD --checksum=sha256:5ac7ab5e4b8ee5ce4d8fb0988f9cb275efcc3f181b4b408179fafee121693311 \
    https://github.com/prometheus/alertmanager/releases/download/v0.28.1/alertmanager-0.28.1.linux-amd64.tar.gz /tmp/
ADD --checksum=sha256:becb950ee80daa8ae7331d77966d94a611af79ad0d3307380907e0ec08f5b4e8 \
    https://github.com/prometheus/node_exporter/releases/download/v1.9.1/node_exporter-1.9.1.linux-amd64.tar.gz /tmp/

RUN cd /tmp && for f in *.tar.gz; do tar -xzf "$f"; done \
 && mv prometheus-*/prometheus prometheus-*/promtool alertmanager-*/alertmanager alertmanager-*/amtool \
       node_exporter-*/node_exporter /usr/local/bin/ \
 && rm -rf /tmp/* \
 && mkdir -p /prometheus /alertmanager /textfile && chown 65534:65534 /prometheus /alertmanager /textfile

COPY prometheus.yml regras.yml alertmanager.yml /etc/monitorizacao/
USER 65534
