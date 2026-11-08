const svg=content=>'<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'+content+'</svg>';
export const navigationIcons={
  'zoom-in':svg('<path d="M12 5v14M5 12h14"/>'),
  'zoom-out':svg('<path d="M5 12h14"/>'),
  compass:svg('<path d="m12 3-5 9h10Z" fill="currentColor" stroke="none"/><path d="m12 21-5-7h10Z" fill="currentColor" opacity=".4" stroke="none"/>'),
  globe:svg('<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>'),
};
