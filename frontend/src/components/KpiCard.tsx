import React from 'react';

interface KpiCardProps {
    label: string;
    value: string | number;
    sub?: string;
    accent?: 'yellow' | 'green' | 'blue' | 'red';
}

const accentClasses: Record<string, string> = {
    yellow: 'text-cp-yellow',
    green: 'text-lime-400',
    blue: 'text-blue-400',
    red: 'text-red-400',
};

const KpiCard: React.FC<KpiCardProps> = ({ label, value, sub, accent = 'yellow' }) => (
    <div className="flex flex-col bg-zinc-950 border border-zinc-800 rounded-xl p-4 gap-1">
        <span className="text-[10px] uppercase tracking-wider text-zinc-500">{label}</span>
        <span className={`text-2xl font-bold ${accentClasses[accent]}`}>{value}</span>
        {sub && <span className="text-xs text-zinc-500">{sub}</span>}
    </div>
);

export default KpiCard;
