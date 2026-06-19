/** Generate a UUID v4 string (Workers runtime provides crypto.randomUUID). */
export const uuid = (): string => crypto.randomUUID();
