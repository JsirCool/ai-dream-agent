import React from 'react';
import { SourceLineageItem } from '../types';

export const StateBadge: React.FC<{ label: string; tone?: 'neutral' | 'success' | 'warning' | 'danger' | 'info' }> = ({
  label,
  tone = 'neutral',
}) => {
  const classes = {
    neutral: 'bg-gray-100 text-gray-600',
    success: 'bg-emerald-50 text-emerald-700',
    warning: 'bg-amber-50 text-amber-700',
    danger: 'bg-red-50 text-red-700',
    info: 'bg-blue-50 text-blue-700',
  }[tone];
  return <span className={`rounded-full px-2.5 py-1 text-[11px] font-bold ${classes}`}>{label}</span>;
};

export const SourceTrail: React.FC<{ items?: SourceLineageItem[]; emptyText?: string }> = ({
  items = [],
  emptyText = '暂无来源链路',
}) => {
  if (!items.length) {
    return (
      <div className="rounded-[14px] border border-dashed border-black/[0.08] bg-white px-4 py-3 text-[12px] text-gray-400">
        {emptyText}
      </div>
    );
  }
  return (
    <div className="grid grid-cols-1 gap-2 md:grid-cols-2 xl:grid-cols-4">
      {items.map((item, index) => (
        <div key={`${item.label}-${index}`} className="rounded-[14px] border border-black/[0.06] bg-white px-4 py-3 shadow-sm">
          <div className="text-[11px] font-bold text-gray-400">{item.label}</div>
          <div className="mt-1 text-[13px] font-bold text-gray-900">{item.value}</div>
          {item.detail && <p className="mt-1 line-clamp-3 text-[11px] leading-relaxed text-gray-500">{item.detail}</p>}
        </div>
      ))}
    </div>
  );
};

export const ExplanationCard: React.FC<{
  title: string;
  summary?: string;
  children?: React.ReactNode;
}> = ({ title, summary, children }) => (
  <section className="rounded-[18px] border border-black/[0.06] bg-white p-4 shadow-sm">
    <div className="text-[13px] font-bold text-gray-900">{title}</div>
    {summary && <p className="mt-1 text-[12px] leading-relaxed text-gray-500">{summary}</p>}
    {children && <div className="mt-3">{children}</div>}
  </section>
);
