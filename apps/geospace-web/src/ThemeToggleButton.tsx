import React from 'react';
import type { GeoSpaceTheme } from './theme';

export interface ThemeToggleButtonProps {
  theme: GeoSpaceTheme;
  onToggle: () => void;
  variant?: 'desktop' | 'mobile';
}

export function ThemeToggleButton({ theme, onToggle, variant = 'desktop' }: ThemeToggleButtonProps) {
  const isLight = theme === 'light';
  const label = isLight ? '切换为暗色模式' : '切换为白色浅色模式';
  const shortText = isLight ? '暗色' : '浅色';

  const icon = isLight ? (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M21 12.79A9 9 0 1 1 11.21 3a7 7 0 0 0 9.79 9.79Z" />
    </svg>
  ) : (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="12" cy="12" r="4.5" />
      <path d="M12 2v2.4M12 19.6V22M4.93 4.93l1.7 1.7M17.37 17.37l1.7 1.7M2 12h2.4M19.6 12H22M4.93 19.07l1.7-1.7M17.37 6.63l1.7-1.7" />
    </svg>
  );

  return (
    <button
      type="button"
      className={variant === 'mobile' ? 'mobile-theme-btn' : 'gs-theme-toggle'}
      aria-label={label}
      title={label}
      aria-pressed={isLight}
      data-theme-toggle="true"
      onClick={onToggle}
    >
      {icon}
      {variant === 'desktop' && <span>{shortText}</span>}
    </button>
  );
}
