"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

/**
 * Hand-rolled SVG charts: no chart dependency, no extra bundle, and every colour comes
 * from the same theme tokens as the rest of the dashboard, so light and dark stay correct.
 * Colours are applied through `style`, not presentation attributes — `var()` does not
 * reliably resolve inside an attribute, but always resolves in a style declaration.
 */

const ACCENT = "rgb(var(--c-accent))";
const SUCCESS = "rgb(var(--c-success))";
const WARNING = "rgb(var(--c-warning))";
const DANGER = "rgb(var(--c-danger))";
const INFO = "rgb(var(--c-info))";
const FAINT = "rgb(var(--c-faint))";

export const CHART_COLORS = { ACCENT, SUCCESS, WARNING, DANGER, INFO, FAINT };

/** Width of the container, measured so labels stay readable on a phone. */
function useWidth<T extends HTMLElement>() {
  const ref = useRef<T | null>(null);
  const [width, setWidth] = useState(0);

  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    setWidth(element.clientWidth);
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver((entries) => {
      const next = entries[0]?.contentRect.width ?? 0;
      if (next > 0) setWidth(next);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  return [ref, width] as const;
}

function niceMax(value: number): number {
  if (value <= 1) return 1;
  const magnitude = 10 ** Math.floor(Math.log10(value));
  const step = value / magnitude;
  const rounded = step <= 1 ? 1 : step <= 2 ? 2 : step <= 5 ? 5 : 10;
  return rounded * magnitude;
}

export interface ChartSeries {
  name: string;
  color: string;
  values: number[];
  /** Set false to draw the line without its filled area. */
  area?: boolean;
}

export function TrendChart({
  labels,
  series,
  height = 210,
  formatValue = (value: number) => String(value),
}: {
  labels: string[];
  series: ChartSeries[];
  height?: number;
  formatValue?: (value: number) => string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const count = labels.length;
  const empty = series.every((item) => item.values.every((value) => value === 0));

  const padLeft = 46;
  const padRight = 14;
  const padTop = 14;
  const padBottom = 26;
  const innerW = Math.max(10, width - padLeft - padRight);
  const innerH = Math.max(10, height - padTop - padBottom);

  const max = niceMax(Math.max(1, ...series.flatMap((item) => item.values)));
  const x = (index: number) => padLeft + (count > 1 ? (index * innerW) / (count - 1) : innerW / 2);
  const y = (value: number) => padTop + innerH * (1 - Math.min(1, value / max));
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((ratio) => max * ratio);
  const labelEvery = Math.max(1, Math.ceil(count / 7));

  return (
    <div>
      <div className="mb-2 flex flex-wrap gap-x-4 gap-y-1">
        {series.map((item) => (
          <span key={item.name} className="inline-flex items-center gap-1.5 text-xs text-muted">
            <span className="h-2 w-2 rounded-full" style={{ backgroundColor: item.color }} />
            {item.name}
            <span className="font-mono text-ink">
              {formatValue(item.values.reduce((sum, value) => sum + value, 0))}
            </span>
          </span>
        ))}
      </div>
      <div ref={ref} className="w-full" style={{ height }}>
        {width > 0 ? (
          <svg width={width} height={height} role="img" aria-label="Biểu đồ theo ngày">
            {ticks.map((tick) => (
              <g key={tick}>
                <line
                  x1={padLeft}
                  x2={width - padRight}
                  y1={y(tick)}
                  y2={y(tick)}
                  strokeDasharray="3 4"
                  style={{ stroke: FAINT, strokeOpacity: 0.3 }}
                />
                <text x={0} y={y(tick) + 4} fontSize={11} style={{ fill: FAINT }}>
                  {formatValue(tick)}
                </text>
              </g>
            ))}

            {empty ? null : (
              <g>
                {series.map((item) => {
                  const line = item.values
                    .map((value, index) => `${index === 0 ? "M" : "L"}${x(index)},${y(value)}`)
                    .join(" ");
                  const shape = `${line} L${x(count - 1)},${y(0)} L${x(0)},${y(0)} Z`;
                  return (
                    <g key={item.name}>
                      {item.area === false ? null : (
                        <path d={shape} style={{ fill: item.color, fillOpacity: 0.12 }} />
                      )}
                      <path
                        d={line}
                        strokeWidth={2}
                        strokeLinejoin="round"
                        strokeLinecap="round"
                        style={{ fill: "none", stroke: item.color }}
                      />
                      {count <= 32
                        ? item.values.map((value, index) => (
                            <circle
                              key={index}
                              cx={x(index)}
                              cy={y(value)}
                              r={2.4}
                              style={{ fill: item.color }}
                            />
                          ))
                        : null}
                    </g>
                  );
                })}
              </g>
            )}

            {labels.map((label, index) =>
              index % labelEvery === 0 || index === count - 1 ? (
                <text
                  key={`${label}-${index}`}
                  x={x(index)}
                  y={height - 6}
                  fontSize={11}
                  textAnchor={index === 0 ? "start" : index === count - 1 ? "end" : "middle"}
                  style={{ fill: FAINT }}
                >
                  {label}
                </text>
              ) : null,
            )}

            {/* Native tooltips: one invisible strip per day, no JS handler needed. */}
            {labels.map((label, index) => (
              <rect
                key={`hit-${label}-${index}`}
                x={x(index) - innerW / Math.max(1, count * 2)}
                y={padTop}
                width={innerW / Math.max(1, count)}
                height={innerH}
                fill="transparent"
              >
                <title>
                  {label}:{" "}
                  {series
                    .map((item) => `${item.name} ${formatValue(item.values[index] ?? 0)}`)
                    .join(" · ")}
                </title>
              </rect>
            ))}
          </svg>
        ) : null}
      </div>
    </div>
  );
}

/** Stacked columns — used for "calls, of which denied and errored". */
export function StackedBars({
  labels,
  segments,
  height = 180,
  formatValue = (value: number) => String(value),
}: {
  labels: string[];
  segments: ChartSeries[];
  height?: number;
  formatValue?: (value: number) => string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const padLeft = 38;
  const padBottom = 24;
  const innerW = Math.max(10, width - padLeft - 10);
  const innerH = Math.max(10, height - 14 - padBottom);
  const totals = labels.map((_, index) =>
    segments.reduce((sum, segment) => sum + (segment.values[index] ?? 0), 0),
  );
  const max = niceMax(Math.max(1, ...totals));
  const slot = innerW / Math.max(1, labels.length);
  const barWidth = Math.max(2, Math.min(26, slot * 0.62));
  const labelEvery = Math.max(1, Math.ceil(labels.length / 7));

  return (
    <div>
      <div className="mb-2 flex flex-wrap gap-x-4 gap-y-1">
        {segments.map((segment) => (
          <span key={segment.name} className="inline-flex items-center gap-1.5 text-xs text-muted">
            <span className="h-2 w-2 rounded-full" style={{ backgroundColor: segment.color }} />
            {segment.name}
            <span className="font-mono text-ink">
              {formatValue(segment.values.reduce((sum, value) => sum + value, 0))}
            </span>
          </span>
        ))}
      </div>
      <div ref={ref} className="w-full" style={{ height }}>
        {width > 0 ? (
          <svg width={width} height={height} role="img" aria-label="Cột chồng theo ngày">
            <line
              x1={padLeft}
              x2={width - 10}
              y1={14 + innerH}
              y2={14 + innerH}
              style={{ stroke: FAINT, strokeOpacity: 0.4 }}
            />
            {labels.map((label, index) => {
              let cursor = 14 + innerH;
              return (
                <g key={`bar-${label}-${index}`}>
                  {segments.map((segment) => {
                    const value = segment.values[index] ?? 0;
                    if (value <= 0) return null;
                    const barHeight = (value / max) * innerH;
                    cursor -= barHeight;
                    return (
                      <rect
                        key={segment.name}
                        x={padLeft + index * slot + (slot - barWidth) / 2}
                        y={cursor}
                        width={barWidth}
                        height={barHeight}
                        rx={2}
                        style={{ fill: segment.color, fillOpacity: 0.9 }}
                      />
                    );
                  })}
                  <rect x={padLeft + index * slot} y={14} width={slot} height={innerH} fill="transparent">
                    <title>
                      {label}:{" "}
                      {segments
                        .map((segment) => `${segment.name} ${formatValue(segment.values[index] ?? 0)}`)
                        .join(" · ")}
                    </title>
                  </rect>
                  {index % labelEvery === 0 || index === labels.length - 1 ? (
                    <text
                      x={padLeft + index * slot + slot / 2}
                      y={height - 6}
                      fontSize={11}
                      textAnchor="middle"
                      style={{ fill: FAINT }}
                    >
                      {label}
                    </text>
                  ) : null}
                </g>
              );
            })}
          </svg>
        ) : null}
      </div>
    </div>
  );
}

/** Horizontal proportional bars — top tools, top spenders, members per plan. */
export function BarList({
  items,
  format = (value: number) => String(value),
  color = ACCENT,
  emptyLabel = "Chưa có dữ liệu.",
}: {
  items: Array<{ label: string; value: number; note?: ReactNode; title?: string }>;
  format?: (value: number) => string;
  color?: string;
  emptyLabel?: string;
}) {
  if (items.length === 0) return <p className="text-xs text-muted">{emptyLabel}</p>;
  const max = Math.max(...items.map((item) => item.value), 1);
  return (
    <ul className="space-y-2">
      {items.map((item) => (
        <li key={item.label} className="space-y-1" title={item.title ?? item.label}>
          <div className="flex items-baseline justify-between gap-2 text-xs">
            <span className="min-w-0 truncate text-ink">{item.label}</span>
            <span className="shrink-0 font-mono tabular-nums text-muted">
              {format(item.value)}
              {item.note ? <span className="ml-2 text-faint">{item.note}</span> : null}
            </span>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-elevated">
            <div
              className="h-full rounded-full transition-[width] duration-500"
              style={{ width: `${Math.max(2, (item.value / max) * 100)}%`, backgroundColor: color }}
            />
          </div>
        </li>
      ))}
    </ul>
  );
}

/** Radial gauge for the live CPU/RAM strip under the log terminal. */
export function Gauge({
  label,
  percent,
  display,
  tone,
}: {
  label: string;
  percent: number;
  display: string;
  tone?: "accent" | "warning" | "danger";
}) {
  const clamped = Math.min(100, Math.max(0, Number.isFinite(percent) ? percent : 0));
  const chosen = tone ?? (clamped > 90 ? "danger" : clamped > 70 ? "warning" : "accent");
  const color = chosen === "danger" ? DANGER : chosen === "warning" ? WARNING : ACCENT;
  const radius = 26;
  const circumference = Math.PI * radius;
  const arc = `M6 34 A${radius} ${radius} 0 0 1 58 34`;
  return (
    <div className="flex items-center gap-3">
      <svg
        width="64"
        height="40"
        viewBox="0 0 64 40"
        role="img"
        aria-label={`${label}: ${clamped.toFixed(0)}%`}
      >
        <path
          d={arc}
          strokeWidth={7}
          strokeLinecap="round"
          style={{ fill: "none", stroke: FAINT, strokeOpacity: 0.3 }}
        />
        <path
          d={arc}
          strokeWidth={7}
          strokeLinecap="round"
          strokeDasharray={`${(clamped / 100) * circumference} ${circumference}`}
          style={{ fill: "none", stroke: color, transition: "stroke-dasharray .5s ease" }}
        />
      </svg>
      <div className="min-w-0 space-y-0.5">
        <p className="panel-title">{label}</p>
        <p className="font-mono text-sm tabular-nums text-ink">{display}</p>
      </div>
    </div>
  );
}

/** Tiny inline sparkline for a stat card. */
export function Sparkline({
  values,
  color = ACCENT,
  width = 76,
  height = 22,
}: {
  values: number[];
  color?: string;
  width?: number;
  height?: number;
}) {
  if (values.length < 2) return null;
  const max = Math.max(...values, 1);
  const step = width / (values.length - 1);
  const path = values
    .map(
      (value, index) =>
        `${index === 0 ? "M" : "L"}${(index * step).toFixed(1)},${(
          height -
          (value / max) * (height - 3)
        ).toFixed(1)}`,
    )
    .join(" ");
  return (
    <svg width={width} height={height} aria-hidden="true">
      <path
        d={path}
        strokeWidth={1.6}
        strokeLinecap="round"
        style={{ fill: "none", stroke: color }}
      />
    </svg>
  );
}
