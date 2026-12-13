import { useMemo, useState } from 'react';

const formatShortDate = (isoDate) => {
  if (!isoDate) return '';
  const parsed = new Date(`${isoDate}T00:00:00`);
  if (Number.isNaN(parsed.getTime())) return isoDate;
  return parsed.toLocaleDateString('en-IN', {
    day: 'numeric',
    month: 'short',
    year: '2-digit',
  });
};

const RatingProgressionChart = ({ progression = [], currentRating = 1000, isProvisional = true }) => {
  const [hoveredIdx, setHoveredIdx] = useState(null);

  const chartData = useMemo(() => {
    if (!Array.isArray(progression) || progression.length === 0) {
      return null;
    }

    const width = 680;
    const height = 250;
    const pad = { top: 24, right: 24, bottom: 42, left: 52 };
    const plotW = width - pad.left - pad.right;
    const plotH = height - pad.top - pad.bottom;

    const ratings = progression.map((p) => Number(p.rating ?? 1000));
    const minRaw = Math.min(...ratings);
    const maxRaw = Math.max(...ratings);

    const step = 50;
    let yMin = Math.floor((minRaw - 35) / step) * step;
    let yMax = Math.ceil((maxRaw + 35) / step) * step;
    if (yMax - yMin < 100) {
      const mid = Math.round((yMin + yMax) / 2 / 25) * 25;
      yMin = mid - 50;
      yMax = mid + 50;
    }

    const xFor = (idx) => {
      if (progression.length === 1) return pad.left + plotW / 2;
      return pad.left + (idx / (progression.length - 1)) * plotW;
    };

    const yFor = (val) => {
      const ratio = (val - yMin) / Math.max(1, yMax - yMin);
      return pad.top + plotH - ratio * plotH;
    };

    const points = progression.map((pt, idx) => ({
      ...pt,
      idx,
      x: xFor(idx),
      y: yFor(Number(pt.rating ?? 1000)),
      labelDate: pt.is_baseline ? 'Start' : formatShortDate(pt.date),
    }));

    const linePath = points
      .map((pt, idx) => `${idx === 0 ? 'M' : 'L'} ${pt.x.toFixed(1)} ${pt.y.toFixed(1)}`)
      .join(' ');

    const areaPath =
      points.length > 0
        ? `${linePath} L ${points[points.length - 1].x.toFixed(1)} ${(pad.top + plotH).toFixed(1)} L ${points[0].x.toFixed(1)} ${(pad.top + plotH).toFixed(1)} Z`
        : '';

    const yTicks = [];
    const tickCount = 4;
    for (let i = 0; i <= tickCount; i += 1) {
      const val = Math.round(yMin + ((yMax - yMin) * i) / tickCount);
      yTicks.push({ val, y: yFor(val) });
    }

    return { width, height, pad, plotW, plotH, points, linePath, areaPath, yTicks };
  }, [progression]);

  if (!chartData) {
    return (
      <div className="bg-[#131313]/80 rounded-2xl border border-outline-variant/15 p-6">
        <div className="flex items-center justify-between mb-4">
          <div>
            <h4 className="text-xs font-mono uppercase tracking-widest text-on-surface-variant font-bold">
              Rating Progression
            </h4>
            <p className="text-xs text-on-surface-variant/60 mt-1">
              IITK tournament trajectory over time
            </p>
          </div>
          <span className="text-xs font-mono text-primary font-bold bg-primary/10 border border-primary/20 px-2.5 py-1 rounded-full">
            {currentRating}{isProvisional ? '?' : ''}
          </span>
        </div>

        <div className="h-44 rounded-xl border border-dashed border-outline-variant/20 bg-[#181717]/60 flex flex-col items-center justify-center text-center px-6">
          <span className="material-symbols-outlined text-3xl text-primary/60 mb-2">show_chart</span>
          <p className="text-sm font-medium text-on-surface">No rated IITK tournaments recorded yet</p>
          <p className="text-xs text-on-surface-variant/70 mt-1 max-w-sm">
            Once tournament ratings are finalized, your rating history after each IITK event will be plotted here.
          </p>
        </div>
      </div>
    );
  }

  const activeIdx =
    hoveredIdx !== null && hoveredIdx >= 0 && hoveredIdx < chartData.points.length
      ? hoveredIdx
      : chartData.points.length - 1;
  const activePoint = chartData.points[activeIdx];

  // Pick sparse X-axis labels when there are many points so labels never collide
  const maxLabels = 6;
  const labelStep = Math.max(1, Math.ceil(chartData.points.length / maxLabels));

  return (
    <div className="bg-[#131313]/80 rounded-2xl border border-outline-variant/15 p-5 sm:p-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mb-4">
        <div>
          <h4 className="text-xs font-mono uppercase tracking-widest text-on-surface-variant font-bold">
            Rating Progression
          </h4>
          <p className="text-xs text-on-surface-variant/60 mt-0.5">
            Hover or tap points to inspect each tournament
          </p>
        </div>

        {/* Selected / Latest Milestone Readout */}
        <div className="flex items-center gap-3 bg-[#1c1b1b] border border-outline-variant/20 rounded-xl px-3.5 py-2">
          <div className="text-right sm:text-left">
            <div className="text-[11px] font-semibold text-on-surface truncate max-w-[190px]">
              {activePoint.title}
            </div>
            <div className="text-[10px] font-mono text-on-surface-variant/70">
              {activePoint.is_baseline
                ? 'Initial Club Baseline'
                : `${formatShortDate(activePoint.date)}${activePoint.score !== null && activePoint.score !== undefined ? ` • ${activePoint.score}/${activePoint.games_played} pts` : ''}`}
            </div>
          </div>
          <div className="flex items-center gap-1.5 pl-2 border-l border-outline-variant/20">
            <span className="text-sm font-mono font-bold text-primary">{activePoint.rating}</span>
            {!activePoint.is_baseline && activePoint.delta !== 0 && (
              <span
                className={`text-[11px] font-mono font-bold px-1.5 py-0.5 rounded ${
                  activePoint.delta > 0
                    ? 'bg-emerald-500/15 text-emerald-400'
                    : 'bg-rose-500/15 text-rose-400'
                }`}
              >
                {activePoint.delta > 0 ? `+${activePoint.delta}` : activePoint.delta}
              </span>
            )}
          </div>
        </div>
      </div>

      <div className="w-full overflow-hidden">
        <svg
          viewBox={`0 0 ${chartData.width} ${chartData.height}`}
          className="w-full h-auto select-none overflow-visible"
          role="img"
          aria-label="IITK rating progression chart"
        >
          <defs>
            <linearGradient id="iitkRatingAreaGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#f2ca50" stopOpacity="0.32" />
              <stop offset="100%" stopColor="#f2ca50" stopOpacity="0.0" />
            </linearGradient>
          </defs>

          {/* Horizontal Y gridlines */}
          {chartData.yTicks.map((tick) => (
            <g key={tick.val}>
              <line
                x1={chartData.pad.left}
                y1={tick.y}
                x2={chartData.width - chartData.pad.right}
                y2={tick.y}
                stroke="rgba(255,255,255,0.07)"
                strokeDasharray="4 4"
              />
              <text
                x={chartData.pad.left - 10}
                y={tick.y + 4}
                textAnchor="end"
                fill="rgba(229,226,225,0.55)"
                fontSize="11"
                fontFamily="monospace"
              >
                {tick.val}
              </text>
            </g>
          ))}

          {/* Active vertical guide */}
          <line
            x1={activePoint.x}
            y1={chartData.pad.top}
            x2={activePoint.x}
            y2={chartData.pad.top + chartData.plotH}
            stroke="rgba(242,202,80,0.3)"
            strokeDasharray="3 3"
          />

          {/* Area & Line */}
          {chartData.areaPath && (
            <path d={chartData.areaPath} fill="url(#iitkRatingAreaGrad)" />
          )}
          <path
            d={chartData.linePath}
            fill="none"
            stroke="#f2ca50"
            strokeWidth="2.75"
            strokeLinecap="round"
            strokeLinejoin="round"
          />

          {/* X-axis labels & interactive points */}
          {chartData.points.map((pt, idx) => {
            const isActive = idx === activeIdx;
            const showXLabel =
              idx === 0 || idx === chartData.points.length - 1 || idx % labelStep === 0;
            return (
              <g key={`${pt.event_id ?? 'base'}-${idx}`}>
                {showXLabel && (
                  <text
                    x={pt.x}
                    y={chartData.height - 12}
                    textAnchor={
                      idx === 0
                        ? 'start'
                        : idx === chartData.points.length - 1
                        ? 'end'
                        : 'middle'
                    }
                    fill={isActive ? '#f2ca50' : 'rgba(229,226,225,0.5)'}
                    fontSize="10.5"
                    fontFamily="monospace"
                  >
                    {pt.labelDate}
                  </text>
                )}

                {isActive && (
                  <circle
                    cx={pt.x}
                    cy={pt.y}
                    r="9"
                    fill="rgba(242,202,80,0.18)"
                  />
                )}
                <circle
                  cx={pt.x}
                  cy={pt.y}
                  r={isActive ? 5.2 : 3.8}
                  fill={pt.is_baseline ? '#1c1b1b' : '#f2ca50'}
                  stroke="#f2ca50"
                  strokeWidth="2"
                />
                {/* Larger transparent hit target */}
                <circle
                  cx={pt.x}
                  cy={pt.y}
                  r="16"
                  fill="transparent"
                  className="cursor-pointer"
                  onMouseEnter={() => setHoveredIdx(idx)}
                  onClick={() => setHoveredIdx(idx)}
                />
              </g>
            );
          })}
        </svg>
      </div>
    </div>
  );
};

export default RatingProgressionChart;
