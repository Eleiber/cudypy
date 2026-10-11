export function routerOrigin(input: string): string {
  const value = input.trim();
  const message = 'Enter a router IP or HTTP(S) address without a path or login details.';
  if (!value || /\s/.test(value)) throw new Error(message);
  const address = value.startsWith('//')
    ? `http:${value}`
    : value.includes('://')
      ? value
      : `http://${value}`;
  try {
    const parsed = new URL(address);
    if (
      !['http:', 'https:'].includes(parsed.protocol) ||
      parsed.username ||
      parsed.password ||
      parsed.search ||
      parsed.hash ||
      parsed.pathname !== '/'
    ) {
      throw new Error(message);
    }
    return parsed.origin;
  } catch {
    throw new Error(message);
  }
}

export function sameRouter(input: string, current: string): boolean {
  try {
    return routerOrigin(input) === routerOrigin(current);
  } catch {
    return false;
  }
}
