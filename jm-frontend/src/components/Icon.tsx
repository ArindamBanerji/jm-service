import type { ReactNode } from 'react'

const shapes: Record<string, ReactNode> = {
  brand: <><path d="m12 2 9 5-9 5-9-5 9-5Z" /><path d="m3 12 9 5 9-5M3 17l9 5 9-5" /></>,
  dashboard: <><path d="m3 10 9-7 9 7M5 9v12h5v-7h4v7h5V9" /></>,
  spaces: <><rect x="3" y="4" width="18" height="6" rx="1.6" /><rect x="3" y="14" width="18" height="6" rx="1.6" /><path d="M7 7h1m-1 10h1" /></>,
  expert: <><path d="M9 17c0-3-4-4-4-8a7 7 0 1 1 14 0c0 4-4 5-4 8ZM9 20h6m-5 3h4" /></>,
  settings: <><path d="m9 3 .6-1h4.8l.7 2.5 2 .9 2.3-.7 2.4 4.1-1.8 1.8v2.8l1.8 1.8-2.4 4.1-2.4-.7-1.9 1-.7 2.4H9.6l-.7-2.5-2-.9-2.3.7-2.4-4.1L4 13.4v-2.8L2.2 8.8l2.4-4.1 2.4.7 1.9-1Z" /><circle cx="12" cy="12" r="3" /></>,
  external: <><path d="M13 3h8v8m-1-7L10 14M10 5H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5" /></>,
  moon: <path d="M20.7 14A9 9 0 0 1 10 3.3 9 9 0 1 0 20.7 14Z" />,
  sun: <><circle cx="12" cy="12" r="4" /><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.4 1.4m11.2 11.2L19 19M5 19l1.4-1.4M17.6 6.4 19 5" /></>,
  bell: <><path d="M5 16c1.5-2 1.5-4 1.5-6a5.5 5.5 0 0 1 11 0c0 2 0 4 1.5 6l1 2H4ZM10 21h4" /></>,
  menu: <path d="M3 6h18M3 12h18M3 18h18" />,
  close: <path d="m5 5 14 14M19 5 5 19" />,
  chevron: <path d="m9 6 6 6-6 6" />,
  tenant: <><rect x="4" y="3" width="16" height="18" rx="2" /><path d="M8 7h1m5 0h1m-7 4h1m5 0h1m-5 10v-5h4v5" /></>,
}

export type IconName = 'brand' | 'dashboard' | 'spaces' | 'expert' | 'settings' | 'external' | 'moon' | 'sun' | 'bell' | 'menu' | 'close' | 'chevron' | 'tenant'
export function Icon({ name }: { name: IconName }) {
  return <svg aria-hidden="true" focusable="false" viewBox="0 0 24 24" width="20" height="20"
    fill="none" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round">{shapes[name]}</svg>
}
