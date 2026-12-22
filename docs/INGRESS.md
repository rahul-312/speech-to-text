# WebSocket admission at the public ingress

The application accepts authenticated sockets only. Each worker limits
connections awaiting a start message to 32 by default for up to 15 seconds.
The PostgreSQL recording cap applies once a stream starts. Configure the
public ingress to bound the total number of open WebSockets before adding
workers or replicas.

For a single NGINX ingress, put the following in the existing `http` block.
The example assumes a TLS-terminating reverse proxy on the same host as
Uvicorn. Replace the loopback upstream for a private service network.

```nginx
limit_conn_zone $server_name zone=speech_sockets:1m;
limit_conn_zone $binary_remote_addr zone=speech_clients:1m;
upstream speech_backend {
    server 127.0.0.1:8000;
}
```

Place this location in the HTTPS virtual host serving the application.

```nginx
location = /ws/transcribe {
    limit_conn speech_sockets 32;
    limit_conn speech_clients 6;
    limit_conn_status 429;
    proxy_pass http://speech_backend;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_read_timeout 600s;
}
```

This example counts active and waiting sockets together. Adjust the per-IP
limit for shared networks. Block direct backend access and trust forwarded
headers only from the ingress. NGINX zones are shared by workers on one
instance. For multiple ingress instances, enforce a common limit at the
outer load balancer or divide a fixed connection budget across instances.
Validate configuration with `nginx -t` and verify the limit and recovery
on staging before rollout. No ingress configuration is activated locally.

See the NGINX guides to [connection limits](https://nginx.org/en/docs/http/ngx_http_limit_conn_module.html)
and [WebSocket proxying](https://nginx.org/en/docs/http/websocket.html).
