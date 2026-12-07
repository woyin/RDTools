package api

import (
	_ "embed"
	"net/http"
)

//go:embed openapi.json
var openAPISpec string

// openAPIGzip caches the gzip encoding of the embedded document.
var openAPIGzip = newGzipCache()

// RegisterOpenAPIRoutes adds the OpenAPI document and its documentation pages.
func (s *Server) RegisterOpenAPIRoutes(mux *http.ServeMux) {
	for _, route := range []struct {
		path        string
		contentType string
		body        []byte
	}{
		{"/openapi.json", "application/json; charset=utf-8", []byte(openAPISpec)},
		{"/docs", "text/html; charset=utf-8", []byte(swaggerUIHTML)},
		{"/docs/oauth2-redirect", "text/html; charset=utf-8", []byte(swaggerOAuthRedirectHTML)},
		{"/redoc", "text/html; charset=utf-8", []byte(redocHTML)},
	} {
		handler := func(w http.ResponseWriter, r *http.Request) {
			w.Header().Set("Content-Type", route.contentType)
			if r.Method == http.MethodHead {
				return
			}
			if compressible(route.path) {
				w.Header().Add("Vary", "Accept-Encoding")
				if acceptsGzip(r.Header.Get("Accept-Encoding")) {
					if body, err := openAPIGzip.body(route.path, "", func() ([]byte, error) { return route.body, nil }); err == nil {
						w.Header().Set("Content-Encoding", "gzip")
						_, _ = w.Write(body)
						return
					}
				}
			}
			_, _ = w.Write(route.body)
		}
		mux.HandleFunc("GET "+route.path, handler)
		mux.HandleFunc("HEAD "+route.path, handler)
	}
}

const swaggerUIHTML = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>RDTools API - Swagger UI</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui.css">
</head>
<body>
<div id="swagger-ui"></div>
<script src="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui-bundle.js"></script>
<script>
SwaggerUIBundle({
  url: '/openapi.json',
  dom_id: '#swagger-ui',
  oauth2RedirectUrl: window.location.origin + '/docs/oauth2-redirect',
  presets: [SwaggerUIBundle.presets.apis, SwaggerUIBundle.SwaggerUIStandalonePreset],
  deepLinking: true
});
</script>
</body>
</html>
`

const swaggerOAuthRedirectHTML = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Swagger UI OAuth2 Redirect</title>
</head>
<body>
<script>
const oauth2 = window.opener?.swaggerUIRedirectOauth2;
if (oauth2) {
  const callbackURL = new URL(window.location.href);
  const query = Object.fromEntries(new URLSearchParams(callbackURL.search || callbackURL.hash.slice(1)));
  const valid = query.state === oauth2.state;
  const flow = oauth2.auth.schema.get('flow');
  if (!valid || query.error) {
    oauth2.errCb({authId: oauth2.auth.name, source: 'auth',
      level: 'error', message: valid ? query.error_description || query.error : 'OAuth2 state mismatch'});
  } else if (['accessCode', 'authorizationCode', 'authorization_code'].includes(flow)) {
    if (query.code) {
      delete oauth2.state;
      oauth2.auth.code = query.code;
      oauth2.callback({auth: oauth2.auth, redirectUrl: oauth2.redirectUrl});
    } else {
      oauth2.errCb({authId: oauth2.auth.name, source: 'auth',
        level: 'error', message: 'OAuth2 authorization code missing'});
    }
  } else {
    oauth2.callback({auth: oauth2.auth, token: query, isValid: valid, redirectUrl: oauth2.redirectUrl});
  }
  window.close();
}
</script>
</body>
</html>
`

const redocHTML = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>RDTools API - ReDoc</title>
</head>
<body>
<redoc spec-url="/openapi.json"></redoc>
<script src="https://cdn.jsdelivr.net/npm/redoc@2/bundles/redoc.standalone.js"></script>
</body>
</html>
`
