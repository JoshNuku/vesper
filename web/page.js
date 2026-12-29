/* About, Terms and Privacy: use the theme chosen in the app. */
const theme = localStorage.getItem('theme_preference') || 'dark';
document.documentElement.setAttribute('data-theme', theme);
document.querySelector('meta[name=theme-color]').content = theme === 'light' ? '#ffffff' : '#09090b';
