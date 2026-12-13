/** @type {import('tailwindcss').Config} */
export default {
    content: [
        "./index.html",
        "./src/**/*.{js,ts,jsx,tsx}",
    ],
    theme: {
        extend: {
            colors: {
                cp: {
                    yellow: '#EAB308', // CrossPilot Gold
                    dark: '#09090B',   // Zinc 950
                    card: '#18181B',   // Zinc 900
                    text: '#FAFAFA',   // Zinc 50
                    muted: '#A1A1AA',  // Zinc 400
                }
            },
            fontFamily: {
                sans: ['Inter', 'sans-serif'],
            }
        },
    },
    plugins: [],
}
