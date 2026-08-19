import type { ComponentType } from 'react';

type NumberCardProps = {
  title: string;
  value: string | number;
  icon?: ComponentType<{ className?: string }>;
  color?: string;
  bgColor?: string;
  subtitle?: string;
};

export default function NumberCard({ title, value, icon: Icon, color = 'text-indigo-600', bgColor = 'bg-indigo-50', subtitle }: NumberCardProps) {
  return (
    <div className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
      <div className="flex items-center justify-between">
        <div>
          <p className="text-sm text-gray-500">{title}</p>
          <p className="mt-1 text-2xl font-semibold text-gray-800">{value}</p>
          {subtitle && <p className="mt-0.5 text-xs text-gray-400">{subtitle}</p>}
        </div>
        {Icon && (
          <div className={`flex h-10 w-10 items-center justify-center rounded-lg ${bgColor}`}>
            <Icon className={`h-5 w-5 ${color}`} />
          </div>
        )}
      </div>
    </div>
  );
}
