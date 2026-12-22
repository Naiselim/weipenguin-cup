(function () {
  var root = document.documentElement;
  try {
    root.classList.toggle(
      'system-dark',
      window.matchMedia('(prefers-color-scheme: dark)').matches,
    );
    var theme = window.localStorage.getItem('cup-theme');
    if (theme) root.dataset.theme = theme;
  } catch (error) {
    // Private browsing may block localStorage; the default theme still works.
  }
})();
