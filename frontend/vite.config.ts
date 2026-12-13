import { defineConfig, loadEnv, Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import { VitePWA } from 'vite-plugin-pwa'

function apiPreconnectPlugin(apiUrl?: string): Plugin {
    return {
        name: 'api-preconnect',
        transformIndexHtml() {
            if (!apiUrl) return [];
            try {
                const origin = new URL(apiUrl).origin;
                return [
                    {
                        tag: 'link',
                        attrs: { rel: 'preconnect', href: origin, crossorigin: '' },
                        injectTo: 'head',
                    },
                ];
            } catch {
                return [];
            }
        },
    };
}

// https://vitejs.dev/config/
export default defineConfig(({ mode }) => {
    const env = loadEnv(mode, process.cwd(), 'VITE_');
    const plugins: Plugin[] = [react()];
    if (env.VITE_API_URL) {
        plugins.push(apiPreconnectPlugin(env.VITE_API_URL));
    }
    plugins.push(
        VitePWA({
            registerType: 'autoUpdate',
            includeAssets: ['favicon.ico', 'apple-touch-icon.png', 'mask-icon.svg'],
            workbox: {
                navigateFallbackDenylist: [
                    /^\/__\/.*$/,
                    /^\/api\//,
                    /^\/health/,
                    /^\/readyz/,
                    /^\/docs/,
                    /^\/openapi\.json/,
                ],
            },
            manifest: {
                name: 'CrossPilot',
                short_name: 'CrossPilot',
                description: 'Your AI-powered Hyrox training companion',
                theme_color: '#000000',
                background_color: '#000000',
                display: 'standalone',
                orientation: 'portrait',
                icons: [
                    {
                        src: 'pwa-192x192.png',
                        sizes: '192x192',
                        type: 'image/png',
                        purpose: 'any'
                    },
                    {
                        src: 'pwa-192x192.png',
                        sizes: '192x192',
                        type: 'image/png',
                        purpose: 'maskable'
                    },
                    {
                        src: 'pwa-512x512.png',
                        sizes: '512x512',
                        type: 'image/png',
                        purpose: 'any'
                    },
                    {
                        src: 'pwa-512x512.png',
                        sizes: '512x512',
                        type: 'image/png',
                        purpose: 'maskable'
                    }
                ]
            }
        })
    );
    return {
        server: {
            proxy: {
                '/api': {
                    target: process.env.VITE_PROXY_TARGET || 'http://localhost:8000',
                    changeOrigin: true,
                },
            },
        },
        build: {
            rollupOptions: {
                output: {
                    manualChunks: {
                        'react-vendor': ['react', 'react-dom', 'react-router-dom'],
                        'ui-vendor': ['lucide-react', '@headlessui/react'],
                        'network': ['axios'],
                    },
                },
            },
        },
        plugins,
    };
})
