import { memo } from "react";

// A decorative sound wave, independent of any recording or recognition state.
export const Artwork = memo(function Artwork() {
  return (
    <svg className="art" viewBox="0 0 900 540" aria-hidden="true" fill="none">
      <defs>
        <linearGradient id="thread">
          <stop stopColor="#935bff" stopOpacity="0" />
          <stop offset=".18" stopColor="#a554ff" />
          <stop offset=".4" stopColor="#c992ff" />
          <stop offset=".65" stopColor="#806aff" />
          <stop offset=".8" stopColor="#698afa" />
          <stop offset="1" stopColor="#4841ed" stopOpacity="0" />
        </linearGradient>
        <linearGradient id="glass" x2=".86" y2="1">
          <stop stopColor="#f6daff" />
          <stop offset=".22" stopColor="#b077ff" />
          <stop offset=".52" stopColor="#7940fa" />
          <stop offset=".8" stopColor="#5341e9" />
          <stop offset="1" stopColor="#989dff" />
        </linearGradient>
        <linearGradient id="rim" x2="1" y2=".65">
          <stop stopColor="white" />
          <stop offset=".4" stopColor="#925afa" />
          <stop offset=".75" stopColor="#dacdff" />
          <stop offset="1" stopColor="#706bff" />
        </linearGradient>
        <linearGradient id="edge">
          <stop stopColor="#c69dff" />
          <stop offset=".08" stopColor="#6638d7" />
          <stop offset=".35" stopColor="#3f19a5" />
          <stop offset=".84" stopColor="#3520a1" />
          <stop offset=".96" stopColor="#938aff" />
          <stop offset="1" stopColor="#4326ad" />
        </linearGradient>
        <filter id="glow" x="-100%" y="-100%" width="300%" height="300%">
          <feGaussianBlur stdDeviation="14" />
        </filter>
        <pattern id="grid" width="26" height="26" patternUnits="userSpaceOnUse">
          <circle cx="1" cy="1" r=".95" fill="currentColor" />
        </pattern>
        <rect id="tile" width="180" height="180" rx="48" />
      </defs>
      <rect width="900" height="540" fill="url(#grid)" opacity=".14" />
      {Array.from({ length: 90 }, (_, i) => (
        <circle
          key={i}
          cx={90 + ((i * 71.2) % 720)}
          cy={85 + ((i * i * 1.77) % 361)}
          r={i % 7 === 0 ? 1.85 : 1}
          fill="currentColor"
          opacity={0.22 + (i % 4) * 0.16}
        />
      ))}
      {[0, 1].map((layer) => (
        <g key={layer} stroke="url(#thread)" strokeWidth=".95">
          {Array.from({ length: 64 }, (_, i) => {
            const t = i / 63,
              y = layer ? 1 : -1;
            return (
              <path
                key={i}
                opacity={0.24 + 0.39 * t}
                d={`M-10 275 C130 ${267 + y * 65 * t} 130 ${360 - y * 220 * t} 235 ${290 - y * 114 * t}
          S340 ${165 + y * 150 * t} 430 272 S580 ${315 - y * 320 * t} 690 ${265 - y * 76 * t} S810 ${290 + y * 90 * t} 920 240`}
              />
            );
          })}
        </g>
      ))}
      <g transform="translate(332 179) rotate(-12 90 90) skewY(-2)">
        <use href="#tile" y="30" filter="url(#glow)" fill="#6121ff" />
        {[58, 34].map((y) => (
          <use
            key={y}
            href="#tile"
            y={y}
            x={y * -0.35}
            fill="#432ccc"
            fillOpacity=".28"
            stroke="url(#rim)"
            strokeWidth="1.5"
          />
        ))}
        {Array.from({ length: 14 }, (_, i) => (
          <use key={i} href="#tile" y={14 - i} x={i * 0.3 - 4} fill="url(#edge)" />
        ))}
        <use href="#tile" fill="url(#glass)" stroke="url(#rim)" strokeWidth="3" />
        <rect x="5" y="5" width="170" height="170" rx="44" stroke="white" opacity=".24" />
        <path d="M9 55Q9 9 55 9H126Q166 9 170 47Q54 55 9 112Z" fill="white" opacity=".09" />
        <g stroke="white" strokeWidth="13" strokeLinecap="round">
          <path d="M40 81v18m25-39v60m25-78v96m25-71v46m25-32v18" />
        </g>
      </g>
    </svg>
  );
});
