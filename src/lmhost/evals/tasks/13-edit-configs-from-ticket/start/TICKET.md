# OPS-212: serve orders over TLS

1. The service listens on port 8443 instead of 8000. The public port stays 443.
2. TLS is on, with the certificate and key that are already in /etc/orders/tls/.
3. The HTTP logger is too noisy in production: it logs warnings and errors only. Other loggers stay as they are.
4. The deployment checks `/health` every 30 seconds.

Change only the configuration files in config/ and deploy/.
