import { jwtVerify, SignJWT } from 'jose';
import { unauthorized } from './errors.js';

export interface JwtPayload {
  sub: string; // user id
  role: string;
  exp?: number;
}

export async function sign(payload: Omit<JwtPayload, 'exp'>, secret: string, expMinutes = 1440): Promise<string> {
  return new SignJWT({ sub: payload.sub, role: payload.role })
    .setProtectedHeader({ alg: 'HS256' })
    .setExpirationTime(`${expMinutes}m`)
    .setIssuedAt()
    .sign(new TextEncoder().encode(secret));
}

export async function verify(token: string, secret: string): Promise<JwtPayload> {
  try {
    const { payload } = await jwtVerify(token, new TextEncoder().encode(secret));
    return payload as unknown as JwtPayload;
  } catch {
    throw unauthorized('Invalid or expired token');
  }
}
