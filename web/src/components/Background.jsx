export default function Background() {
  return <div className="bg-layer" aria-hidden="true">
    <svg viewBox="0 0 1440 900" preserveAspectRatio="xMidYMid slice">
      <circle className="bg-orb orb-one" cx="260" cy="180" r="220" fill="var(--bg-orb-1)" />
      <circle className="bg-orb orb-two" cx="1180" cy="120" r="260" fill="var(--bg-orb-2)" />
      <circle className="bg-orb orb-three" cx="800" cy="820" r="300" fill="var(--bg-orb-3)" />
      <g className="bg-grid" opacity="0.35">
        {Array.from({ length: 13 }, (_, i) => <line key={`v${i}`} x1={i * 120} y1="0" x2={i * 120} y2="900" />)}
        {Array.from({ length: 9 }, (_, i) => <line key={`h${i}`} x1="0" y1={i * 120} x2="1440" y2={i * 120} />)}
      </g>
    </svg>
  </div>
}
