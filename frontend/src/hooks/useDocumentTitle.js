import { useEffect } from 'react';
import { APP_INFO } from '../utils/navigation.js';

export function useDocumentTitle(pageTitle) {
  useEffect(() => {
    document.title = pageTitle
      ? `${pageTitle} | ${APP_INFO.name}`
      : APP_INFO.name;
  }, [pageTitle]);
}
