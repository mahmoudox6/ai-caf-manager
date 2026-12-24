export async function responseError(
  response: Response,
  fallback: string,
): Promise<Error> {
  try {
    const payload = (await response.json()) as { error?: unknown };
    return new Error(
      typeof payload.error === "string" ? payload.error : fallback,
    );
  } catch {
    return new Error(fallback);
  }
}
