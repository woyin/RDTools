export function permissionKey(role, resource, action) {
  return `${role}:${resource}:${action}`;
}
