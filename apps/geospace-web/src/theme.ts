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
      const desktopTheme = normalizeTheme((window as any).geospaceDesktop?.getTheme?.());
      if (desktopTheme) return desktopTheme;
    }
  } catch {
    // Ignore native bridge error
  }
  return 'dark';
}

export function applyDocumentTheme(
  theme: GeoSpaceTheme,
  options: { persist?: boolean; notifyAndroid?: boolean; notifyDesktop?: boolean } = {}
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
  if (options.notifyDesktop !== false) {
    try {
      if (typeof window !== 'undefined') {
        const res = (window as any).geospaceDesktop?.setTheme?.(theme);
        if (res && typeof res.catch === 'function') {
          res.catch(() => {});
        }
      }
    } catch {
      // Ignore desktop bridge error
    }
  }
  return theme;
}

export function useGeoSpaceTheme(): [GeoSpaceTheme, () => void, (next: GeoSpaceTheme) => void] {
  const [theme, setThemeState] = useState<GeoSpaceTheme>(() => resolveInitialTheme());
  const pendingEffectOptionsRef = useRef<{
    persist: boolean;
    notifyAndroid: boolean;
    notifyDesktop: boolean;
  } | null>(null);

  useEffect(() => {
    const opts = pendingEffectOptionsRef.current ?? {
      persist: true,
      notifyAndroid: true,
      notifyDesktop: true,
    };
    pendingEffectOptionsRef.current = null;
    applyDocumentTheme(theme, opts);
  }, [theme]);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const onStorage = (event: StorageEvent) => {
      if (event.key !== THEME_STORAGE_KEY) return;
      const next = normalizeTheme(event.newValue);
      if (!next) return;
      applyDocumentTheme(next, { persist: false, notifyAndroid: true, notifyDesktop: true });
      pendingEffectOptionsRef.current = {
        persist: false,
        notifyAndroid: false,
        notifyDesktop: false,
      };
      setThemeState(next);
    };
    const win = window as any;
    const handler = (raw: unknown) => {
      const next = normalizeTheme(raw);
      if (!next) return;
      applyDocumentTheme(next, { persist: true, notifyAndroid: false, notifyDesktop: true });
      pendingEffectOptionsRef.current = {
        persist: false,
        notifyAndroid: false,
        notifyDesktop: false,
      };
      setThemeState(next);
    };
    const unsubscribeDesktop = win.geospaceDesktop?.onThemeChanged?.((payload: unknown) => {
      const rawTheme =
        typeof payload === 'object' && payload !== null ? (payload as any).theme : payload;
      const source =
        typeof payload === 'object' && payload !== null ? (payload as any).source : undefined;
      const next = normalizeTheme(rawTheme);
      if (!next) return;
      if (source === 'system') {
        try {
          if (typeof localStorage !== 'undefined') {
            localStorage.removeItem(THEME_STORAGE_KEY);
          }
        } catch {
          // Ignore storage access failure
        }
        applyDocumentTheme(next, { persist: false, notifyAndroid: true, notifyDesktop: false });
      } else {
        applyDocumentTheme(next, { persist: true, notifyAndroid: true, notifyDesktop: false });
      }
      pendingEffectOptionsRef.current = {
        persist: false,
        notifyAndroid: false,
        notifyDesktop: false,
      };
      setThemeState(next);
    });
    window.addEventListener('storage', onStorage);
    win.__geospaceSetTheme = handler;
    return () => {
      window.removeEventListener('storage', onStorage);
      if (typeof unsubscribeDesktop === 'function') {
        unsubscribeDesktop();
      }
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
