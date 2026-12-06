import { useCallback, useEffect, useRef, useState } from 'react';

export type GeoSpaceTheme = 'dark' | 'light';

export const THEME_STORAGE_KEY = 'geospace-theme';

export function normalizeTheme(value: unknown): GeoSpaceTheme | null {
  if (typeof value !== 'string') return null;
  const normalized = value.trim().toLowerCase();
  return normalized === 'light' || normalized === 'dark' ? normalized : null;
}

export function resolveInitialTheme(): GeoSpaceTheme {
  try {
    if (typeof localStorage !== 'undefined') {
      const saved = normalizeTheme(localStorage.getItem(THEME_STORAGE_KEY));
      if (saved) return saved;
    }
  } catch {
    // Ignore storage access restriction
  }
  try {
    if (typeof window !== 'undefined') {
      const androidTheme = normalizeTheme((window as any).GeoSpaceAndroid?.getTheme?.());
      if (androidTheme) return androidTheme;
    }
  } catch {
    // Ignore native bridge error
  }
  return 'dark';
}

export function applyDocumentTheme(
  theme: GeoSpaceTheme,
  options: { persist?: boolean; notifyAndroid?: boolean } = {}
): GeoSpaceTheme {
  if (typeof document !== 'undefined') {
    const root = document.documentElement;
    if (root) {
      root.dataset.theme = theme;
      root.style.colorScheme = theme;
    }
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) {
      meta.setAttribute('content', theme === 'light' ? '#ffffff' : '#0f131a');
    }
  }
  if (options.persist !== false) {
    try {
      if (typeof localStorage !== 'undefined') {
        localStorage.setItem(THEME_STORAGE_KEY, theme);
      }
    } catch {
      // Ignore storage persistence failure
    }
  }
  if (options.notifyAndroid !== false) {
    try {
      if (typeof window !== 'undefined') {
        (window as any).GeoSpaceAndroid?.setTheme?.(theme);
      }
    } catch {
      // Ignore native bridge error
    }
  }
  return theme;
}

export function useGeoSpaceTheme(): [GeoSpaceTheme, () => void, (next: GeoSpaceTheme) => void] {
  const [theme, setThemeState] = useState<GeoSpaceTheme>(() => resolveInitialTheme());
  const skipAndroidNotifyRef = useRef(false);

  useEffect(() => {
    const notifyAndroid = !skipAndroidNotifyRef.current;
    skipAndroidNotifyRef.current = false;
    applyDocumentTheme(theme, { persist: true, notifyAndroid });
  }, [theme]);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const onStorage = (event: StorageEvent) => {
      if (event.key !== THEME_STORAGE_KEY) return;
      const next = normalizeTheme(event.newValue);
      if (!next) return;
      applyDocumentTheme(next, { persist: false, notifyAndroid: true });
      skipAndroidNotifyRef.current = true;
      setThemeState(next);
    };
    const win = window as any;
    const handler = (raw: unknown) => {
      const next = normalizeTheme(raw);
      if (!next) return;
      applyDocumentTheme(next, { persist: true, notifyAndroid: false });
      skipAndroidNotifyRef.current = true;
      setThemeState(next);
    };
    window.addEventListener('storage', onStorage);
    win.__geospaceSetTheme = handler;
    return () => {
      window.removeEventListener('storage', onStorage);
      if (win.__geospaceSetTheme === handler) {
        delete win.__geospaceSetTheme;
      }
    };
  }, []);

  const setTheme = useCallback((next: GeoSpaceTheme) => {
    const normalized = normalizeTheme(next);
    if (normalized) setThemeState(normalized);
  }, []);

  const toggleTheme = useCallback(() => {
    setThemeState(prev => (prev === 'light' ? 'dark' : 'light'));
  }, []);

  return [theme, toggleTheme, setTheme];
}
