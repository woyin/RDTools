# Coding-agent sandbox

`Dockerfile` builds the versioned base image `rdtools-coding-sandbox:0.1.0`.
It provides Python 3.14.7, Git, CA certificates, and the non-root `coder`
account. Each coding attempt mounts only its recorded workspace at
`/workspace`; the root filesystem is read-only, `/tmp` is a bounded tmpfs, and
the default network is disabled.

`ModelProxy.Dockerfile` builds `rdtools-model-proxy:0.1.0`. In `restricted`
mode the executor gives the coding container a unique Docker `--internal`
network and starts one proxy sidecar on that network plus a regular egress
network. The coding process receives only an attempt-scoped, expiring token;
the sidecar reads the upstream provider key from a private, read-only file,
pins DNS resolution to public addresses, and forwards only to the configured
allowlisted HTTPS origin. It rejects redirects and never treats `HTTP_PROXY`
or `NO_PROXY` as a security boundary. The regular egress network is created on
first use when absent; an existing network marked internal is rejected.

The image is an execution base. Add the approved ACP CLI to a derived image,
pin that CLI version, and set `ACPAgentConfig.command` / `args` to paths that
exist inside that image. Configure `code_agent.executor_mode=container` and
`code_agent.container.image` to select it. Container startup errors fail the
coding attempt, and never start the configured command on the host.

Build the base image from the repository root:

```bash
docker build --tag rdtools-coding-sandbox:0.1.0 \
  --file backend/sandbox/Dockerfile backend/sandbox
docker build --tag rdtools-model-proxy:0.1.0 \
  --file backend/sandbox/ModelProxy.Dockerfile backend
```

Run the real ACP/container integration checks when a Docker daemon is
available:

```bash
cd backend
RDTOOLS_RUN_CONTAINER_TESTS=1 uv run pytest -q tests/test_acp_container_integration.py
```

The integration suite builds a uniquely tagged image, exercises ACP stdio over
`docker attach`, verifies workspace-only file access, checks exit status and
bounded stop behavior, then removes its containers and test images. It also
starts the restricted proxy path and confirms an OpenAI-compatible streaming
response works while direct public-IP, host database-port, and metadata
connections fail. That probe verifies the provider key is absent from agent
environment, logs, and workspace artifacts. Run the ordinary repeatable
policy tests without Docker using `uv run pytest -q tests/test_model_proxy.py
tests/test_container_egress.py` from `backend/`.
