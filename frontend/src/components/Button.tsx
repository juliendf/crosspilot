import React from 'react';
import { clsx, type ClassValue } from 'clsx';
import { twMerge } from 'tailwind-merge';

function cn(...inputs: ClassValue[]) {
    return twMerge(clsx(inputs));
}

interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
    variant?: 'primary' | 'secondary' | 'outline' | 'ghost' | 'danger';
    size?: 'sm' | 'md' | 'lg' | 'icon';
}

const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
    ({ className, variant = 'primary', size = 'md', ...props }, ref) => {
        return (
            <button
                ref={ref}
                className={cn(
                    "inline-flex items-center justify-center rounded-lg font-medium transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-zinc-400 disabled:pointer-events-none disabled:opacity-50",
                    {
                        'bg-cp-yellow text-black hover:bg-yellow-400 shadow-lg shadow-yellow-500/10': variant === 'primary',
                        'bg-zinc-800 text-zinc-100 hover:bg-zinc-700 border border-zinc-700': variant === 'secondary',
                        'border border-zinc-700 bg-transparent hover:bg-zinc-800 text-zinc-100': variant === 'outline',
                        'hover:bg-zinc-800 text-zinc-100': variant === 'ghost',
                        'bg-red-600 text-white hover:bg-red-700 shadow-lg shadow-red-500/10': variant === 'danger',
                        'h-8 px-3 text-xs': size === 'sm',
                        'h-10 px-4 py-2': size === 'md',
                        'h-12 px-8': size === 'lg',
                        'h-10 w-10': size === 'icon',
                    },
                    className
                )}
                {...props}
            />
        );
    }
);

Button.displayName = 'Button';

export default Button;
