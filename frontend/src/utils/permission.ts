export function permissionKey(role: string, resource: string, action: string): string {
  return `${role}:${resource}:${action}`;
}
