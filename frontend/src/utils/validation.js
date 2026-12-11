const EMAIL_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function isValidEmail(value) {
  if (typeof value !== 'string') return false;
  return EMAIL_REGEX.test(value.trim());
}

export function getSafeRedirectPath(locationState, fallback = '/') {
  const from = locationState?.from;
  if (!from || typeof from.pathname !== 'string') {
    return fallback;
  }
  const pathname = from.pathname;
  if (!pathname.startsWith('/') || pathname.startsWith('//')) {
    return fallback;
  }
  if (pathname === '/login' || pathname === '/register') {
    return fallback;
  }
  const search = typeof from.search === 'string' ? from.search : '';
  const hash = typeof from.hash === 'string' ? from.hash : '';
  return `${pathname}${search}${hash}`;
}
