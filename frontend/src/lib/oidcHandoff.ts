// One-time OIDC handoff code plumbing shared by the API client, the auth
// provider and the login screen.
//
// The backend puts the single-use code in the URL fragment (#oidc_handoff=...)
// after the OIDC callback so it never reaches server access logs. The fragment
// is stripped from the address bar as soon as the login screen captures it.

export function readOidcHandoff(): string {
  const hash = typeof window.location.hash === 'string' ? window.location.hash : '';
  const raw = hash.startsWith('#') ? hash.slice(1) : hash;
  return new URLSearchParams(raw).get('oidc_handoff') ?? '';
}

export function stripOidcHandoff(): void {
  const pathname = typeof window.location.pathname === 'string' ? window.location.pathname : '/login';
  const search = typeof window.location.search === 'string' ? window.location.search : '';
  window.history.replaceState(null, '', pathname + search);
}

/** True while the browser is on /login carrying a not-yet-exchanged handoff
 * fragment. Any token still in storage belongs to a superseded session. */
export function hasPendingOidcHandoff(): boolean {
  return window.location.pathname === '/login' && readOidcHandoff() !== '';
}
