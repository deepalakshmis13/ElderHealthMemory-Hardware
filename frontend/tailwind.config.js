/** @type {import('tailwindcss').Config} */

// Design tokens (UI redesign). `brand` is the sage / dark-teal scale; `slate` is
// re-tinted towards the green neutrals so every existing page picks up the new
// theme without renaming classes. slate-900 = body text #263B34, slate-50 = page
// background #F6F8F5, brand-50 = pale green #EAF2ED, brand-600 = primary #477D6C
// (4.7:1 on white), brand-700 = dark teal #245B4B. `accent` is the lavender.
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        brand: {
          50: '#EAF2ED',
          100: '#D7E7DD',
          200: '#B7D2C3',
          300: '#92B8A5',
          400: '#6B9C88',
          500: '#578B7A',
          600: '#477D6C',
          700: '#245B4B',
          800: '#1D4A3D',
          900: '#163A30',
        },
        slate: {
          50: '#F6F8F5',
          100: '#EEF2EE',
          200: '#DFE6E1',
          300: '#C8D3CC',
          400: '#9DAEA5',
          500: '#71847B',
          600: '#53665D',
          700: '#3F5149',
          800: '#30443C',
          900: '#263B34',
        },
        accent: {
          50: '#F4F2FB',
          100: '#E9E6F6',
          200: '#D4CEEC',
          400: '#A9A0D5',
          600: '#7468B3',
          700: '#5A4F95',
          900: '#352D63',
        },
      },
      fontFamily: {
        sans: ['"Segoe UI"', 'system-ui', '-apple-system', 'Roboto', 'Arial', 'sans-serif'],
      },
    },
  },
  plugins: [],
};
