import React, { useState, useEffect } from 'react';
import { RefreshCw, TrendingUp } from 'lucide-react';
import KpiCard from './KpiCard';
import BreakdownTable from './BreakdownTable';
import { getRegenerationAnalytics, RegenerationAnalytics } from '../services/adminService';

const AnalyticsTab: React.FC = () => {
    const [data, setData] = useState<RegenerationAnalytics | null>(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    const fetchAnalytics = async () => {
        setLoading(true);
        setError(null);
        try {
            const result = await getRegenerationAnalytics();
            setData(result);
        } catch (err) {
            console.error('Failed to fetch analytics', err);
            setError('Failed to load analytics data.');
        } finally {
            setLoading(false);
        }
    };

    useEffect(() => {
        fetchAnalytics();
    }, []);

    if (loading) {
        return <div className="p-12 text-center text-zinc-500">Loading analytics...</div>;
    }

    if (error || !data) {
        return (
            <div className="p-12 text-center text-red-400 bg-zinc-900 border border-zinc-800 rounded-xl">
                {error ?? 'No data available.'}
            </div>
        );
    }

    const presetRows = data.byPreset.map((p) => ({
        label: p.preset === 'none' ? '(none)' : p.preset,
        generations: p.totalGenerations,
        regenerations: p.totalRegenerations,
        rate: p.regenerationRate,
    }));

    const bandRows = data.byIntensityBand.map((b) => ({
        label: b.band,
        generations: b.totalGenerations,
        regenerations: b.totalRegenerations,
        rate: b.regenerationRate,
    }));

    return (
        <div className="space-y-6">
            {/* Header */}
            <div className="flex items-center justify-between">
                <h2 className="text-xl font-bold text-zinc-200 flex items-center gap-2">
                    <TrendingUp size={20} className="text-cp-yellow" />
                    Regeneration KPIs
                </h2>
                <button
                    onClick={fetchAnalytics}
                    className="flex items-center gap-1.5 text-xs text-zinc-400 hover:text-white transition-colors px-3 py-1.5 rounded-lg border border-zinc-800 hover:border-zinc-600"
                >
                    <RefreshCw size={14} />
                    Refresh
                </button>
            </div>

            {/* All-time KPIs */}
            <div>
                <p className="text-xs uppercase tracking-wider text-zinc-500 mb-3">All Time</p>
                <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
                    <KpiCard label="Total Generations" value={data.totalGenerations} accent="blue" />
                    <KpiCard label="Total Regenerations" value={data.totalRegenerations} accent="yellow" />
                    <KpiCard
                        label="Overall Regen Rate"
                        value={`${(data.overallRegenerationRate * 100).toFixed(1)}%`}
                        sub="regenerations / generations"
                        accent={data.overallRegenerationRate > 0.5 ? 'red' : data.overallRegenerationRate > 0.25 ? 'yellow' : 'green'}
                    />
                </div>
            </div>

            {/* 30-day KPIs */}
            <div>
                <p className="text-xs uppercase tracking-wider text-zinc-500 mb-3">Last 30 Days</p>
                <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
                    <KpiCard label="Generations (30d)" value={data.last30DaysGenerations} accent="blue" />
                    <KpiCard label="Regenerations (30d)" value={data.last30DaysRegenerations} accent="yellow" />
                    <KpiCard
                        label="Regen Rate (30d)"
                        value={`${(data.last30DaysRate * 100).toFixed(1)}%`}
                        accent={data.last30DaysRate > 0.5 ? 'red' : data.last30DaysRate > 0.25 ? 'yellow' : 'green'}
                    />
                </div>
            </div>

            {/* Breakdowns */}
            <div className="grid md:grid-cols-2 gap-4">
                <BreakdownTable title="By Training Preset" rows={presetRows} />
                <BreakdownTable title="By Intensity Band" rows={bandRows} />
            </div>

            {data.computedAt && (
                <p className="text-xs text-zinc-600 text-right">
                    Computed at {new Date(data.computedAt).toLocaleString()}
                </p>
            )}
        </div>
    );
};

export default AnalyticsTab;
