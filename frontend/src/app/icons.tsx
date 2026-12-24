import type { SVGProps } from "react";

type IconProps = SVGProps<SVGSVGElement>;

const base = (props: IconProps) => ({
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 2.2,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  "aria-hidden": true,
  focusable: false,
  ...props,
});

export const IconBack = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M15 5l-7 7 7 7" />
  </svg>
);

export const IconBulb = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M9 18h6M10 21h4M12 3a6 6 0 00-3.6 10.8c.7.5 1.1 1.3 1.1 2.2h5c0-.9.4-1.7 1.1-2.2A6 6 0 0012 3z" />
  </svg>
);

export const IconFlip = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M7 4v14m0 0l-3-3m3 3l3-3M17 20V6m0 0l-3 3m3-3l3 3" />
  </svg>
);

export const IconFlag = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M6 21V4m0 0h10l-2 4 2 4H6" />
  </svg>
);

export const IconHalf = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M5 9l3-3v8M16 5L8 19M15 14.5c0-1.1.9-2 2-2s2 .8 2 1.8c0 1.8-4 2.2-4 4.7h4" />
  </svg>
);

export const IconUndo = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M9 14L4 9l5-5M4 9h10.5a5.5 5.5 0 010 11H11" />
  </svg>
);

export const IconPause = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M9 5v14M15 5v14" />
  </svg>
);

export const IconDownload = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M12 4v11m0 0l-4-4m4 4l4-4M5 20h14" />
  </svg>
);

export const IconFirst = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M6 5v14M18 6l-7 6 7 6" />
  </svg>
);

export const IconPrev = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M15 6l-6 6 6 6" />
  </svg>
);

export const IconNext = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M9 6l6 6-6 6" />
  </svg>
);

export const IconLast = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M18 5v14M6 6l7 6-7 6" />
  </svg>
);

export const IconX = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M6 6l12 12M18 6L6 18" />
  </svg>
);

export const IconSearch = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M10.5 17a6.5 6.5 0 100-13 6.5 6.5 0 000 13zM15.5 15.5L20 20" />
  </svg>
);

export const IconRetry = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M4 12a8 8 0 1 0 2.4-5.7M4 4v4.5h4.5" />
  </svg>
);

export const IconPlay = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M7 5l12 7-12 7z" />
  </svg>
);

/** A line leaving the game's own: an alternative game. */
export const IconBranch = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M7 4v16M17 9.5c0 4.5-4.5 5.5-9.6 8.2" />
    <circle cx="17" cy="6.5" r="2.6" />
  </svg>
);

/** Back to where the line left the game. */
export const IconReturn = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M9 5L4 10l5 5M4 10h10a6 6 0 016 6v3" />
  </svg>
);

export const IconEye = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z" />
    <path d="M12 14.5a2.5 2.5 0 100-5 2.5 2.5 0 000 5z" />
  </svg>
);

export const IconBoard = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M4 4h16v16H4z" />
    <path d="M4 4h8v8H4zM12 12h8v8h-8z" fill="currentColor" />
  </svg>
);

export const IconSend = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M4 12l16-8-6 16-2.5-6.5zM11.5 13.5L20 4" />
  </svg>
);

export const IconCog = (p: IconProps) => (
  <svg {...base(p)}>
    <path d="M12 15a3 3 0 100-6 3 3 0 000 6z" />
    <path d="M19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 11-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 110-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z" />
  </svg>
);

/** Silhouette of the TomChess knight, drawn for this mark. */
const KNIGHT = "M16.5 57.5V54q0-1.5 1.5-1.5h4c.6-5.2 3.5-11 9.5-17.5l-11 5.2q-3 1-5-.6c-2.2-1.8-1.7-4.6-1.7-4.6l3.2-6.2 7.5-7.3 5.5-3 3.5-5 3.3 6c6.2 3 9.7 9.5 9.7 18.5v14.5h1.5q1.5 0 1.5 1.5v3.5z";

/**
 * The TomChess mark: a filed index card (play tab, red head rule) carrying a knight drawn for
 * TomChess, on its own graphite tile. The knight stands inside the card and a card-coloured rim
 * keeps it clear of the rule. Fixed colours so it reads the same on any card or rail and matches
 * public/favicon.svg, the source of every PWA icon.
 */
export const Logo = (p: IconProps) => (
  <svg viewBox="0 0 64 64" aria-hidden="true" focusable="false" {...p}>
    <rect width="64" height="64" rx="14" fill="#1b222c" />
    <rect x="4" y="10" width="56" height="49.5" rx="3.5" fill="#eef2f6" />
    <path d="M24 5h18l3 5H21z" fill="#f2c94c" />
    <path d="M4 17h56" stroke="#d4493d" strokeWidth="3" />
    <path d={KNIGHT} fill="#eef2f6" stroke="#eef2f6" strokeWidth="3" strokeLinejoin="round" />
    <path d={KNIGHT} fill="#19222d" />
    <circle cx="27" cy="25.5" r="2.3" fill="#eef2f6" />
  </svg>
);
