interface BakeSlotMarkProps {
  size?: number;
  className?: string;
}

/**
 * BakeSlot logomark: a circle of 15-minute clock tick marks with one sliced
 * cake wedge in layered patisserie green and blue.
 */
export function BakeSlotMark({ size = 32, className }: BakeSlotMarkProps) {
  const cx = 20;
  const cy = 20;
  const rOuter = 15.5;
  const rInnerMain = 12.6;
  const rInnerMajor = 11.4;

  // 16 tick marks around the perimeter; ticks 1, 2, 3 (-67.5°, -45°, -22.5°) belong to the cut cake slice (-90° to -18°).
  const ticks = Array.from({ length: 16 }, (_, idx) => {
    const angleDeg = -90 + idx * 22.5;
    const rad = (angleDeg * Math.PI) / 180;
    const inSlice = idx >= 0 && idx <= 3;
    const isQuarter = idx % 4 === 0;
    const rInner = isQuarter ? rInnerMajor : rInnerMain;
    const dx = inSlice ? 1.5 : 0;
    const dy = inSlice ? -1.5 : 0;
    return {
      idx,
      inSlice,
      isQuarter,
      x1: (cx + dx + Math.cos(rad) * rInner).toFixed(2),
      y1: (cy + dy + Math.sin(rad) * rInner).toFixed(2),
      x2: (cx + dx + Math.cos(rad) * rOuter).toFixed(2),
      y2: (cy + dy + Math.sin(rad) * rOuter).toFixed(2),
    };
  });

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 40 40"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden="true"
    >
      {/* Subtle outer ledger ring */}
      <path
        d="M 33.4 13.7 A 14.5 14.5 0 1 1 20 5.5"
        stroke="#23352E"
        strokeOpacity="0.22"
        strokeWidth="1.2"
        strokeLinecap="round"
      />

      {/* Lifted cake slice wedge (12 o'clock to ~2:30) */}
      <g transform="translate(1.5 -1.5)">
        <path
          d="M 20 20 L 20 4.5 A 15.5 15.5 0 0 1 34.3 14.1 Z"
          fill="#DDEFE3"
        />
        <path
          d="M 20 20 L 20 9.6 A 10.4 10.4 0 0 1 29.6 16.0 Z"
          fill="#A9CDB5"
        />
        <path
          d="M 20 20 L 20 14.6 A 5.4 5.4 0 0 1 25.0 18.0 Z"
          fill="#2F5F8A"
          fillOpacity="0.88"
        />
        <path
          d="M 20 20 L 20 4.5 A 15.5 15.5 0 0 1 34.3 14.1 Z"
          stroke="#2F6B4F"
          strokeWidth="1.6"
          strokeLinejoin="round"
        />
      </g>

      {/* 15-minute slot tick marks forming the dial and slice edge */}
      {ticks.map((t) => (
        <line
          key={t.idx}
          x1={t.x1}
          y1={t.y1}
          x2={t.x2}
          y2={t.y2}
          stroke={t.inSlice ? "#2F6B4F" : "#23352E"}
          strokeOpacity={t.inSlice ? 1 : t.isQuarter ? 0.85 : 0.4}
          strokeWidth={t.isQuarter || t.inSlice ? "1.8" : "1.25"}
          strokeLinecap="round"
        />
      ))}

      {/* Center spindle */}
      <circle cx="20" cy="20" r="1.7" fill="#23352E" />
    </svg>
  );
}
