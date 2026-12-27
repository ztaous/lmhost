# service.json

The deploy tool reads these fields:

- `service`: the service name.
- `image`: the container image.
- `ports`: a list of `{"container": <port in the container>, "public": <port on the load balancer>}`.
- `env`: environment variables for the container.
- `health` (optional): `{"path": <URL path>, "interval": <seconds between checks>}`.
