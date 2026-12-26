FROM node:26@sha256:92161bd46fb90ae229ff170d73c37f231bb152f52d2264b72b8ac5d00c760f21 AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build
ARG GIT_COMMIT=unknown
RUN printf '{"commit":"%s"}\n' "$GIT_COMMIT" > dist/version.json

FROM golang:1.26-alpine@sha256:4d2cf55d41880773be5cf6ad35fbdd53d3555d44e476a7892594482eac973bbe AS build
WORKDIR /src
COPY backend-go/go.mod backend-go/go.sum ./
RUN go mod download
COPY backend-go/ ./
RUN CGO_ENABLED=0 go build -trimpath -o /out/rdtools-server ./cmd/server && \
    CGO_ENABLED=0 go build -trimpath -o /out/rdtools-migrate ./cmd/migrate && \
    CGO_ENABLED=0 go build -trimpath -o /out/rdtools-admin ./cmd/admin && \
    CGO_ENABLED=0 go build -trimpath -o /out/rdtools-mcp ./cmd/mcp

FROM alpine@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e
RUN apk add --no-cache ca-certificates git tzdata && \
    addgroup -S rdtools && adduser -S -G rdtools rdtools && \
    mkdir -p /app/uploads /app/code_agent_workspaces && chown -R rdtools:rdtools /app
COPY --from=build /out/ /usr/local/bin/
COPY --from=frontend /frontend/dist /app/static
# Build outputs inherit source modes; make static assets world-readable so the
# unprivileged runtime user can serve files such as favicon.svg (not 403).
RUN chmod -R a+rX /app/static
ARG GIT_COMMIT=unknown
ENV RDTOOLS_BUILD_COMMIT=$GIT_COMMIT RDTOOLS_LISTEN_ADDR=:8000
WORKDIR /app
USER rdtools
EXPOSE 8000 8081
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 CMD ["rdtools-server", "readiness"]
ENTRYPOINT ["rdtools-server"]
