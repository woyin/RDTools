# Coding-agent sandbox

`Dockerfile` builds the versioned base image `rdtools-coding-sandbox:0.1.0`.
It provides Python 3.14.7, Git, CA certificates, and the non-root `coder`
account. Each coding attempt mounts only its recorded workspace at
`/workspace`; the root filesystem is read-only, `/tmp` is a bounded tmpfs, and
the default network is disabled.

The image is an execution base. Add the approved ACP CLI to a derived image,
pin that CLI version, and set `ACPAgentConfig.command` / `args` to paths that
exist inside that image. Configure `code_agent.executor_mode=container` and
`code_agent.container.image` to select it. Container startup errors fail the
coding attempt, and never start the configured command on the host.

Build the base image from the repository root:

```bash
docker build --tag rdtools-coding-sandbox:0.1.0 \
  --file backend/sandbox/Dockerfile backend/sandbox
```

Run the real ACP/container integration checks when a Docker daemon is
available:

```bash
cd backend
RDTOOLS_RUN_CONTAINER_TESTS=1 uv run pytest -q tests/test_acp_container_integration.py
```

The integration suite builds a uniquely tagged image, exercises ACP stdio over
`docker attach`, verifies workspace-only file access, checks exit status and
bounded stop behavior, then removes its containers and test image.
