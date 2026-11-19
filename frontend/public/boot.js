// Before the app loads: the language, direction and theme of the last visit (or of the browser and computer), so
// the first paint is already right to left in Hebrew and dark in dark mode. A file, not an inline script: the
// Content-Security-Policy allows scripts from the portal itself only.
;(function () {
  var root = document.documentElement
  function stored(key) {
    try {
      return window.localStorage.getItem(key)
    } catch (e) {
      return null
    }
  }
  var language = stored('esm.language')
  if (language !== 'en' && language !== 'he') {
    var tags = navigator.languages && navigator.languages.length ? navigator.languages : [navigator.language || '']
    language = 'en'
    for (var i = 0; i < tags.length; i++) {
      var primary = String(tags[i] || '').toLowerCase().split('-')[0]
      if (primary === 'he' || primary === 'iw') { language = 'he'; break }
      if (primary === 'en') break
    }
  }
  var theme = stored('esm.theme')
  if (theme !== 'light' && theme !== 'dark') {
    theme = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
  }
  root.lang = language
  root.dir = language === 'he' ? 'rtl' : 'ltr'
  root.dataset.theme = theme
  root.style.colorScheme = theme
})()
