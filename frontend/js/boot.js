// Runs before the first paint: restore the saved language and theme.
(function () {
  try {
    var root = document.documentElement;
    var lang = localStorage.getItem('ccr.lang');
    var theme = localStorage.getItem('ccr.theme');

    if (lang === 'ar' || lang === 'en') {
      root.lang = lang;
      root.dir = lang === 'ar' ? 'rtl' : 'ltr';
    }

    if (theme === 'light' || theme === 'dark') {
      root.dataset.theme = theme;
    }
  } catch (error) {
    // Keep default preferences.
  }
})();
