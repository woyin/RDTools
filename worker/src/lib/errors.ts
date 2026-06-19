/** HTTP error with status code, mirroring FastAPI's HTTPException usage. */
export class HttpError extends Error {
  constructor(
    public status: number,
    message: string,
    public detail?: unknown,
  ) {
    super(message);
    this.name = 'HttpError';
  }
}

export const badRequest = (msg = 'Bad Request', detail?: unknown) =>
  new HttpError(400, msg, detail);
export const unauthorized = (msg = 'Unauthorized') => new HttpError(401, msg);
export const forbidden = (msg = 'Forbidden') => new HttpError(403, msg);
export const notFound = (msg = 'Not Found') => new HttpError(404, msg);
export const conflict = (msg = 'Conflict', detail?: unknown) =>
  new HttpError(409, msg, detail);
export const unprocessable = (msg = 'Unprocessable Entity', detail?: unknown) =>
  new HttpError(422, msg, detail);
export const internal = (msg = 'Internal Server Error') =>
  new HttpError(500, msg);
