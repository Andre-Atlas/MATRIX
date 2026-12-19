/** Errors raised by the SDK. `MatrixApiError` carries the HTTP status and the server's `detail`. */

export class MatrixError extends Error {
  constructor(message: string, options?: { cause?: unknown }) {
    super(message, options);
    this.name = "MatrixError";
  }
}

export class MatrixApiError extends MatrixError {
  readonly status: number;
  readonly method: string;
  readonly path: string;
  /** The server's `detail` field when the body was JSON, otherwise the start of the body. */
  readonly detail: unknown;

  constructor(method: string, path: string, status: number, detail: unknown) {
    const text = typeof detail === "string" ? detail : JSON.stringify(detail);
    super(`${method} ${path}: HTTP ${status}${text ? ` ${text.slice(0, 300)}` : ""}`);
    this.name = "MatrixApiError";
    this.status = status;
    this.method = method;
    this.path = path;
    this.detail = detail;
  }
}
